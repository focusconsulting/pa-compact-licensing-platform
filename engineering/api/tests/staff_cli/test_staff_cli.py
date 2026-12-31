"""The staff command-line tool, calling the API in the same process as the signed-in user."""

import time
import uuid
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from sqlmodel import col, select

from licensing_api.repo.user import User
from staff_cli import __main__ as cli
from staff_cli.client import StaffApi
from staff_cli.settings import Settings
from tests.factories import make_user
from tests.route_helpers import run_on_app_event_loop


def _unique_email(label: str) -> str:
    return f'{label}.{uuid.uuid4().hex[:12]}@example.com'


@pytest.fixture
def insert_user(client, route_db_session) -> Callable[..., str]:
    """Return a function that inserts a user into the database the app reads in this test, and returns their email.

    The function takes the user's role, their state when the role has one, and any other columns.
    """

    def _make_user_and_return_email(role: str, state_code: str | None = None, **fields) -> str:
        email = _unique_email(role)
        run_on_app_event_loop(
            client,
            lambda: make_user(
                route_db_session, email=email, role=role, state_code=state_code, **fields
            ),
        )
        return email

    return _make_user_and_return_email


@pytest.fixture
def fetch_stored_user(client, route_db_session) -> Callable[[str], User]:
    """Return a function that reads the user with an email from the database, as the API left them."""

    async def _fetch_user_by_email(email: str) -> User:
        user = (await route_db_session.scalars(select(User).where(col(User.email) == email))).one()
        await route_db_session.refresh(user)
        return user

    return lambda email: run_on_app_event_loop(client, lambda: _fetch_user_by_email(email))


@pytest.fixture
def api_calls() -> list[str]:
    """Return the list that ``run_staff_cli_as`` adds the method and path of each request the tool sends to."""
    return []


@pytest.fixture
def run_staff_cli_as(
    client, route_db_session, api_calls, auth_header, save_sign_in
) -> Callable[..., int]:
    """Return a function that runs the tool with the arguments given, signed in as the user with the email given, and returns its exit code.

    The app in this process answers the tool's requests.
    """

    def _send_request_to_the_app(request: httpx.Request) -> httpx.Response:
        api_calls.append(f'{request.method} {request.url.path}')
        return client.request(
            request.method, request.url.path, headers=request.headers, content=request.content
        )

    def _run_staff_cli(signed_in_email: str, *argv: str) -> int:
        expires_in_an_hour = int(time.time()) + 3600
        header = auth_header(signed_in_email, exp=expires_in_an_hour)
        save_sign_in(header['Authorization'].removeprefix('Bearer '))
        return cli.main(list(argv), transport=httpx.MockTransport(_send_request_to_the_app))

    return _run_staff_cli


def _pick_stored_account_fields(account: User) -> dict[str, Any]:
    """Return the columns of ``account`` that creating an account sets from the tool's arguments."""
    return account.model_dump(
        include={'given_name', 'family_name', 'role', 'state_code', 'is_active', 'permissions'}
    )


def test_a_state_administrator_can_create_staff_in_their_state(
    insert_user, fetch_stored_user, api_calls, run_staff_cli_as, capsys
):
    ks_state_admin = insert_user('state_admin', 'KS', permissions={'KS': ['admin']})
    email = _unique_email('new')

    exit_code = run_staff_cli_as(
        ks_state_admin,
        *('staff', 'create', email, '--state', 'KS', '--role', 'state_staff'),
        *'--given-name Jo --family-name Smith --grant write --grant read_private'.split(),
    )

    assert exit_code == 0
    assert capsys.readouterr().out == (
        f'{email} (Jo Smith): state_staff in KS, active\nGrants: read_private, write\n'
    )
    assert _pick_stored_account_fields(fetch_stored_user(email)) == {
        'given_name': 'Jo',
        'family_name': 'Smith',
        'role': 'state_staff',
        'state_code': 'KS',
        'is_active': True,
        'permissions': {'KS': ['read_private', 'write']},
    }
    assert api_calls == ['GET /api/me', 'POST /api/states/KS/staff']


def test_a_state_administrator_can_resend_an_invitation_in_their_state(
    insert_user, api_calls, run_staff_cli_as, capsys
):
    ks_state_admin = insert_user('state_admin', 'KS', permissions={'KS': ['admin']})
    email = insert_user(
        'state_staff', 'KS', given_name='Jo', family_name='Smith', permissions={'KS': ['write']}
    )

    exit_code = run_staff_cli_as(ks_state_admin, 'staff', 'resend-invite', email, '--state', 'KS')

    assert exit_code == 0
    assert (
        capsys.readouterr().out == f'{email} (Jo Smith): state_staff in KS, active\nGrants: write\n'
    )
    assert api_calls == ['GET /api/me', 'POST /api/states/KS/staff/resend-invite']


def test_a_state_administrator_can_replace_grants_in_their_state(
    insert_user, fetch_stored_user, api_calls, run_staff_cli_as, capsys
):
    ks_state_admin = insert_user('state_admin', 'KS', permissions={'KS': ['admin']})
    email = insert_user(
        'state_staff', 'KS', given_name='Jo', family_name='Smith', permissions={'KS': ['write']}
    )

    exit_code = run_staff_cli_as(
        ks_state_admin, 'staff', 'permit', email, '--state', 'KS', '--grant', 'read_private'
    )

    assert exit_code == 0
    assert capsys.readouterr().out == (
        f'{email} (Jo Smith): state_staff in KS, active\nGrants: read_private\n'
    )
    assert fetch_stored_user(email).permissions == {'KS': ['read_private']}
    assert api_calls == ['GET /api/me', 'PUT /api/states/KS/staff/permissions']


def test_a_state_administrator_can_reset_an_authenticator_in_their_state(
    insert_user, api_calls, run_staff_cli_as, capsys
):
    ks_state_admin = insert_user('state_admin', 'KS', permissions={'KS': ['admin']})
    email = insert_user(
        'state_staff', 'KS', given_name='Jo', family_name='Smith', permissions={'KS': ['write']}
    )

    exit_code = run_staff_cli_as(ks_state_admin, 'user', 'reset-mfa', email, '--state', 'KS')

    assert exit_code == 0
    assert (
        capsys.readouterr().out == f'{email} (Jo Smith): state_staff in KS, active\nGrants: write\n'
    )
    assert api_calls == ['GET /api/me', 'POST /api/states/KS/staff/reset-mfa']


def test_a_state_administrator_can_deactivate_staff_in_their_state(
    insert_user, fetch_stored_user, api_calls, run_staff_cli_as, capsys
):
    ks_state_admin = insert_user('state_admin', 'KS', permissions={'KS': ['admin']})
    email = insert_user(
        'state_staff', 'KS', given_name='Jo', family_name='Smith', permissions={'KS': ['write']}
    )

    exit_code = run_staff_cli_as(ks_state_admin, 'staff', 'deactivate', email, '--state', 'KS')

    assert exit_code == 0
    assert capsys.readouterr().out == (
        f'{email} (Jo Smith): state_staff in KS, deactivated\nGrants: write\n'
    )
    assert fetch_stored_user(email).is_active is False
    assert api_calls == ['GET /api/me', 'POST /api/states/KS/staff/deactivate']


def test_a_compact_admin_replacing_grants_in_a_state_calls_the_commission_route(
    insert_user, fetch_stored_user, api_calls, run_staff_cli_as
):
    compact_admin = insert_user('compact_admin')
    email = insert_user('state_staff', 'KS', permissions={'KS': ['write']})

    exit_code = run_staff_cli_as(
        compact_admin, 'staff', 'permit', email, '--state', 'KS', '--grant', 'read_ssn'
    )

    assert exit_code == 0
    assert fetch_stored_user(email).permissions == {'KS': ['read_ssn']}
    assert api_calls == ['GET /api/me', 'PUT /api/commission/states/KS/staff/permissions']


def test_creating_without_a_state_makes_a_commission_account_through_the_admin_route(
    insert_user, fetch_stored_user, api_calls, run_staff_cli_as, capsys
):
    system_admin = insert_user('admin')
    email = _unique_email('commission')

    exit_code = run_staff_cli_as(
        system_admin, 'staff', 'create', email, '--given-name', 'Sam', '--family-name', 'Lee'
    )

    assert exit_code == 0
    assert capsys.readouterr().out == f'{email} (Sam Lee): compact_admin, active\nGrants: none\n'
    assert _pick_stored_account_fields(fetch_stored_user(email)) == {
        'given_name': 'Sam',
        'family_name': 'Lee',
        'role': 'compact_admin',
        'state_code': None,
        'is_active': True,
        'permissions': {'*': []},
    }
    assert api_calls == ['POST /api/admin/staff']


def test_reset_mfa_without_a_state_calls_the_commission_reset_route(
    insert_user, api_calls, run_staff_cli_as, capsys
):
    compact_admin = insert_user('compact_admin')
    email = insert_user('state_staff', 'MO', given_name='Jo', family_name='Smith')

    exit_code = run_staff_cli_as(compact_admin, 'user', 'reset-mfa', email)

    assert exit_code == 0
    assert (
        capsys.readouterr().out == f'{email} (Jo Smith): state_staff in MO, active\nGrants: none\n'
    )
    assert api_calls == ['POST /api/commission/users/reset-mfa']


def test_resending_an_invitation_to_a_deactivated_account_prints_the_apis_409(
    insert_user, run_staff_cli_as, capsys
):
    ks_state_admin = insert_user('state_admin', 'KS', permissions={'KS': ['admin']})
    email = insert_user('state_staff', 'KS', is_active=False)

    exit_code = run_staff_cli_as(ks_state_admin, 'staff', 'resend-invite', email, '--state', 'KS')

    assert exit_code == 1
    assert capsys.readouterr().err == ('Refused (409 USER_INACTIVE: The account is deactivated)\n')


def test_a_state_administrator_deactivating_staff_in_another_state_prints_the_apis_403(
    insert_user, fetch_stored_user, run_staff_cli_as, capsys
):
    ks_state_admin = insert_user('state_admin', 'KS', permissions={'KS': ['admin']})
    email = insert_user('state_staff', 'OK')

    exit_code = run_staff_cli_as(ks_state_admin, 'staff', 'deactivate', email, '--state', 'OK')

    assert exit_code == 1
    assert capsys.readouterr().err == 'Refused (403 FORBIDDEN: You have no access to OK)\n'
    assert fetch_stored_user(email).is_active is True


def test_creating_a_state_account_without_a_role_prints_the_apis_422(
    insert_user, run_staff_cli_as, capsys
):
    ks_state_admin = insert_user('state_admin', 'KS', permissions={'KS': ['admin']})

    exit_code = run_staff_cli_as(
        ks_state_admin,
        *('staff', 'create', _unique_email('new'), '--state', 'KS'),
        *('--given-name', 'Jo', '--family-name', 'Smith'),
    )

    assert exit_code == 1
    assert capsys.readouterr().err == 'Refused (422 VALIDATION_ERROR: body.role: Field required)\n'


def _reset_mfa_against_a_stand_in_api(handler: Callable[[httpx.Request], httpx.Response]) -> int:
    """Run the tool's command that resets an authenticator, with ``handler`` answering in place of the API, and return its exit code."""
    return cli.main(['user', 'reset-mfa', 'jo@example.com'], transport=httpx.MockTransport(handler))


def test_a_response_that_is_not_from_the_api_is_printed_as_it_came(
    save_sign_in, build_test_signed_id_token, capsys
):
    save_sign_in(build_test_signed_id_token())

    exit_code = _reset_mfa_against_a_stand_in_api(
        lambda request: httpx.Response(502, text='Bad Gateway')
    )

    assert exit_code == 1
    assert capsys.readouterr().err == 'Refused (502 Bad Gateway)\n'


def test_an_unreachable_api_exits_one_and_names_its_address(
    save_sign_in, build_test_signed_id_token, capsys
):
    save_sign_in(build_test_signed_id_token())

    def _raise_connection_refused(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError('Connection refused')

    assert _reset_mfa_against_a_stand_in_api(_raise_connection_refused) == 1
    assert capsys.readouterr().err == (
        f'Could not reach the API at {Settings().api_base_url}: Connection refused\n'
    )


def test_an_unknown_command_exits_with_a_usage_error(capsys):
    with pytest.raises(SystemExit) as exit_info:
        cli.main(['staff', 'promote', 'jo@example.com'])

    assert exit_info.value.code == 2
    assert "invalid choice: 'promote'" in capsys.readouterr().err


def _build_staff_api_answering_me_as_state_admin(paths_asked: list[str]) -> StaffApi:
    """Build the tool's API client against a stand-in API that answers every request as ``GET /api/me`` answers a state administrator.

    The path of each request is added to ``paths_asked``.
    """

    def _answer_me_as_state_admin(request: httpx.Request) -> httpx.Response:
        paths_asked.append(request.url.path)
        return httpx.Response(200, json={'data': {'role': 'state_admin'}})

    transport = httpx.MockTransport(_answer_me_as_state_admin)
    return StaffApi(httpx.Client(base_url='http://api', transport=transport))


def test_building_two_paths_asks_the_api_for_the_callers_role_once():
    # Both paths depend on the caller's role, which the tool reads from ``GET /api/me``. The second
    # path reuses the answer to the first.
    paths_asked: list[str] = []
    api = _build_staff_api_answering_me_as_state_admin(paths_asked)

    api.get_staff_path('KS')
    api.get_reset_mfa_path('KS')

    assert paths_asked == ['/api/me']


def test_a_state_code_typed_in_small_letters_is_in_capitals_in_the_path():
    api = _build_staff_api_answering_me_as_state_admin([])

    assert api.get_staff_path('ks') == '/api/states/KS/staff'
    assert api.get_reset_mfa_path('ks') == '/api/states/KS/staff/reset-mfa'
