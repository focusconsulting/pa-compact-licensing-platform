"""The staff command-line tool, calling the API in the same process as the signed-in operator."""

import time
import uuid
from collections.abc import Callable

import httpx
import pytest
from sqlmodel import col, select

from licensing_api.repo.user import User
from staff_cli import __main__ as cli
from staff_cli.client import StaffApi
from tests.factories import make_user


def _unique_email(label: str) -> str:
    return f'{label}.{uuid.uuid4().hex[:12]}@example.com'


@pytest.fixture
def add_user(client, route_db_session) -> Callable[..., str]:
    """Adds a user to the route session and returns their email."""

    def _add(role: str, state_code: str | None = None, **fields) -> str:
        email = _unique_email(role)
        client.portal.call(
            lambda: make_user(
                route_db_session, email=email, role=role, state_code=state_code, **fields
            )
        )
        return email

    return _add


@pytest.fixture
def fetch_stored_user(client, route_db_session) -> Callable[[str], User]:
    """Reads back the user with an email, as the API left them."""

    async def _read(email: str) -> User:
        user = (await route_db_session.scalars(select(User).where(col(User.email) == email))).one()
        await route_db_session.refresh(user)
        return user

    return lambda email: client.portal.call(_read, email)


@pytest.fixture
def api_calls() -> list[str]:
    """The method and path of each request the tool sends, filled in as the tool sends them."""
    return []


@pytest.fixture
def run_staff_cli_as(
    client, route_db_session, api_calls, auth_header, save_sign_in
) -> Callable[..., int]:
    """Runs the tool logged in as ``operator``, with its requests answered by the app in this process."""

    def _through_the_app(request: httpx.Request) -> httpx.Response:
        api_calls.append(f'{request.method} {request.url.path}')
        return client.request(
            request.method, request.url.path, headers=request.headers, content=request.content
        )

    def _run(operator: str, *argv: str) -> int:
        expires_in_an_hour = int(time.time()) + 3600
        header = auth_header(operator, exp=expires_in_an_hour)
        save_sign_in(header['Authorization'].removeprefix('Bearer '))
        return cli.main(list(argv), transport=httpx.MockTransport(_through_the_app))

    return _run


def test_a_state_administrator_creates_reinvites_changes_and_deactivates_staff_in_their_state(
    add_user, fetch_stored_user, api_calls, run_staff_cli_as, capsys
):
    operator = add_user('state_admin', 'KS', permissions={'KS': ['admin']})
    email = _unique_email('new')

    created = run_staff_cli_as(
        operator,
        *('staff', 'create', email, '--state', 'ks', '--role', 'state_staff'),
        *('--given-name', 'Jo', '--family-name', 'Smith', '--grant', 'write'),
        *('--grant', 'read_private'),
    )
    created_output = capsys.readouterr().out
    reinvited = run_staff_cli_as(operator, 'staff', 'resend-invite', email, '--state', 'KS')
    permitted = run_staff_cli_as(
        operator, 'staff', 'permit', email, '--state', 'KS', '--grant', 'read_private'
    )
    reset = run_staff_cli_as(operator, 'user', 'reset-mfa', email, '--state', 'KS')
    deactivated = run_staff_cli_as(operator, 'staff', 'deactivate', email, '--state', 'KS')

    assert (created, reinvited, permitted, reset, deactivated) == (0, 0, 0, 0, 0)
    assert created_output == (
        f'{email} (Jo Smith): state_staff in KS, active\nGrants: read_private, write\n'
    )
    assert capsys.readouterr().out.endswith(
        'state_staff in KS, deactivated\nGrants: read_private\n'
    )
    user = fetch_stored_user(email)
    assert (user.permissions, user.is_active) == ({'KS': ['read_private']}, False)
    assert [call for call in api_calls if call != 'GET /api/me'] == [
        'POST /api/states/KS/staff',
        'POST /api/states/KS/staff/resend-invite',
        'PUT /api/states/KS/staff/permissions',
        'POST /api/states/KS/staff/reset-mfa',
        'POST /api/states/KS/staff/deactivate',
    ]


def test_commission_staff_act_in_a_state_through_the_commission_routes(
    add_user, fetch_stored_user, api_calls, run_staff_cli_as
):
    operator = add_user('compact_admin')
    email = add_user('state_staff', 'KS', permissions={'KS': ['write']})

    assert (
        run_staff_cli_as(operator, 'staff', 'permit', email, '--state', 'KS', '--grant', 'read_ssn')
        == 0
    )

    assert fetch_stored_user(email).permissions == {'KS': ['read_ssn']}
    assert api_calls == ['GET /api/me', 'PUT /api/commission/states/KS/staff/permissions']


def test_without_a_state_the_system_operator_manages_commission_accounts(
    add_user, fetch_stored_user, api_calls, run_staff_cli_as, capsys
):
    operator = add_user('admin')
    email = _unique_email('commission')

    exit_code = run_staff_cli_as(
        operator, 'staff', 'create', email, '--given-name', 'Sam', '--family-name', 'Lee'
    )

    assert exit_code == 0
    assert capsys.readouterr().out == f'{email} (Sam Lee): compact_admin, active\nGrants: none\n'
    assert fetch_stored_user(email).role == 'compact_admin'
    assert api_calls == ['POST /api/admin/staff']


def test_without_a_state_the_commission_resets_any_staff_members_authenticator(
    add_user, api_calls, run_staff_cli_as
):
    operator = add_user('compact_admin')
    email = add_user('state_staff', 'MO')

    assert run_staff_cli_as(operator, 'user', 'reset-mfa', email) == 0

    assert api_calls == ['POST /api/commission/users/reset-mfa']


def test_a_deactivated_account_is_not_sent_a_new_invitation(add_user, run_staff_cli_as, capsys):
    operator = add_user('state_admin', 'KS', permissions={'KS': ['admin']})
    email = add_user('state_staff', 'KS', is_active=False)

    exit_code = run_staff_cli_as(operator, 'staff', 'resend-invite', email, '--state', 'KS')

    assert exit_code == 1
    assert capsys.readouterr().err == ('Refused (409 USER_INACTIVE: The account is deactivated)\n')


def test_a_state_administrator_is_refused_in_another_state(
    add_user, fetch_stored_user, run_staff_cli_as, capsys
):
    operator = add_user('state_admin', 'KS', permissions={'KS': ['admin']})
    email = add_user('state_staff', 'OK')

    exit_code = run_staff_cli_as(operator, 'staff', 'deactivate', email, '--state', 'OK')

    assert exit_code == 1
    assert capsys.readouterr().err == 'Refused (403 FORBIDDEN: You have no access to OK)\n'
    assert fetch_stored_user(email).is_active is True


def test_the_apis_reasons_for_refusing_a_change_are_printed(add_user, run_staff_cli_as, capsys):
    operator = add_user('state_admin', 'KS', permissions={'KS': ['admin']})

    exit_code = run_staff_cli_as(
        operator,
        *('staff', 'create', _unique_email('new'), '--state', 'KS'),
        *('--given-name', 'Jo', '--family-name', 'Smith'),
    )

    assert exit_code == 1
    assert capsys.readouterr().err == 'Refused (422 VALIDATION_ERROR: body.role: Field required)\n'


def _reset_mfa_against_a_stand_in_api(handler: Callable[[httpx.Request], httpx.Response]) -> int:
    return cli.main(['user', 'reset-mfa', 'jo@example.com'], transport=httpx.MockTransport(handler))


def test_a_response_that_is_not_from_the_api_is_printed_as_it_came(
    save_sign_in, unsigned_id_token, capsys
):
    save_sign_in(unsigned_id_token())

    exit_code = _reset_mfa_against_a_stand_in_api(
        lambda request: httpx.Response(502, text='Bad Gateway')
    )

    assert exit_code == 1
    assert capsys.readouterr().err == 'Refused (502 Bad Gateway)\n'


def test_an_api_that_cannot_be_reached_is_reported(save_sign_in, unsigned_id_token, capsys):
    save_sign_in(unsigned_id_token())

    def _refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError('Connection refused')

    assert _reset_mfa_against_a_stand_in_api(_refuse) == 1
    assert capsys.readouterr().err.startswith('Could not reach the API at http')


def test_an_unknown_command_exits_with_a_usage_error(capsys):
    with pytest.raises(SystemExit) as exit_info:
        cli.main(['staff', 'promote', 'jo@example.com'])

    assert exit_info.value.code == 2
    assert "invalid choice: 'promote'" in capsys.readouterr().err


def test_the_operators_role_is_asked_for_once_per_run():
    asked = []

    def _me(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.path)
        return httpx.Response(200, json={'data': {'role': 'state_admin'}})

    api = StaffApi(httpx.Client(base_url='http://api', transport=httpx.MockTransport(_me)))

    assert api.staff_path('ks') == '/api/states/KS/staff'
    assert api.reset_mfa_path('ks') == '/api/states/KS/staff/reset-mfa'
    assert asked == ['/api/me']
