"""require() and public(), through routes as clients call them (ADR-0009)."""

import uuid
from collections.abc import AsyncGenerator, Callable, Generator
from dataclasses import dataclass
from functools import partial
from typing import Annotated
from unittest.mock import patch

import pytest
from fastapi import APIRouter, Depends, FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute, iter_route_contexts
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import (
    AsyncConnection,
    AsyncEngine,
    AsyncSession,
    AsyncTransaction,
    async_object_session,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from licensing_api.config import Settings, get_settings
from licensing_api.dependencies import get_db_session
from licensing_api.errors import (
    AppError,
    ErrorCode,
    app_error_handler,
    http_exception_handler,
    validation_error_handler,
)
from licensing_api.permissions import (
    COMMISSION_GRANTS_KEY,
    GRANTABLE_PERMISSIONS,
    ROLE_PERMISSIONS,
    Permission,
    Role,
    RouteAccess,
    get_route_access,
    public,
    require,
)
from licensing_api.repo.user import User
from tests.conftest import TEST_SETTINGS
from tests.factories import get_pool_for_role, make_user
from tests.permission_matrix import PERMISSION_MATRIX, MatrixRow
from tests.route_helpers import run_on_app_event_loop

router = APIRouter()


@router.get('/signed-in', name='Signed in', description='Any active user')
async def signed_in(caller: Annotated[User, require()]) -> dict[str, str]:
    return {'email': caller.email}


@router.get(
    '/states/{state_code}/write',
    name='State write',
    description='Write in the path state',
    dependencies=[require(Permission.WRITE, state_param='state_code')],
)
async def state_write(state_code: str) -> dict[str, str]:
    return {'state': state_code}


@router.get(
    '/states/{state_code}/private',
    name='State private read',
    description='Read private data in the path state',
    dependencies=[require(Permission.READ_PRIVATE, state_param='state_code')],
)
async def state_private(state_code: str) -> dict[str, str]:
    return {'state': state_code}


@router.get(
    '/own-state/write',
    name='Own state write',
    description="Write in the caller's own state",
    dependencies=[require(Permission.WRITE)],
)
async def own_state_write() -> dict[str, str]:
    return {'ok': 'yes'}


@router.get(
    '/me/record',
    name='Own record',
    description='A PA managing their own record',
    dependencies=[require(Permission.MANAGE_OWN_RECORD)],
)
async def own_record() -> dict[str, str]:
    return {'ok': 'yes'}


@router.get(
    '/commission/ssn',
    name='Commission SSN',
    description='Reveal an SSN across every state',
    dependencies=[require(Permission.COMPACT_ADMIN), require(Permission.READ_SSN)],
)
async def commission_ssn() -> dict[str, str]:
    return {'ok': 'yes'}


@router.get('/open', name='Open', description='Anyone', dependencies=[public()])
async def open_route() -> dict[str, str]:
    return {'ok': 'yes'}


async def _get_email_of_caller_with_write(
    caller: Annotated[User, require(Permission.WRITE)],
) -> str:
    return caller.email


@router.get('/nested', name='Nested', description='Declares access through another dependency')
async def nested(email: Annotated[str, Depends(_get_email_of_caller_with_write)]) -> dict[str, str]:
    return {'email': email}


@router.get('/undeclared', name='Undeclared', description='Has a dependency, but no declaration')
async def undeclared(settings: Annotated[Settings, Depends(get_settings)]) -> dict[str, str]:
    return {'environment': settings.environment}


def _build_test_app() -> FastAPI:
    test_app = FastAPI()
    # Each ignore below: Starlette types a handler as taking any Exception, and these take one subclass.
    test_app.add_exception_handler(AppError, app_error_handler)  # type: ignore[arg-type]
    test_app.add_exception_handler(HTTPException, http_exception_handler)  # type: ignore[arg-type]
    test_app.add_exception_handler(RequestValidationError, validation_error_handler)  # type: ignore[arg-type]
    test_app.include_router(router)
    test_app.include_router(_build_matrix_router())
    test_app.dependency_overrides[get_settings] = lambda: TEST_SETTINGS
    return test_app


ClientAndInsertUser = tuple[TestClient, Callable[..., User]]


@pytest.fixture
def client_and_insert_user(client, jwks) -> Generator[ClientAndInsertUser]:
    """A client for the test routes above, and a function that inserts a user those routes can see.

    The function takes the user's email and any other ``User`` fields. Every user is rolled back
    when the test ends.
    """
    test_app = _build_test_app()
    with (
        patch('licensing_api.auth._get_jwks', return_value=jwks),
        TestClient(test_app) as test_client,
    ):

        async def _open_session_in_a_transaction() -> tuple[
            AsyncEngine, AsyncConnection, AsyncTransaction, AsyncSession
        ]:
            engine = create_async_engine(TEST_SETTINGS.db_url, poolclass=NullPool)
            connection = await engine.connect()
            transaction = await connection.begin()
            session = AsyncSession(
                bind=connection, join_transaction_mode='create_savepoint', expire_on_commit=False
            )
            return engine, connection, transaction, session

        # Runs each coroutine on the event loop the test client's requests use.
        portal = test_client.portal
        assert portal is not None
        engine, connection, transaction, session = portal.call(_open_session_in_a_transaction)

        async def _get_test_session() -> AsyncGenerator[AsyncSession]:
            yield session

        test_app.dependency_overrides[get_db_session] = _get_test_session

        def insert_user(email: str, **fields: object) -> User:
            # The ID that auth_header puts in the token for this email, as if the user had signed in before.
            fields.setdefault('public_id', uuid.uuid5(uuid.NAMESPACE_URL, email))
            return portal.call(partial(make_user, session, email=email, **fields))

        try:
            yield test_client, insert_user
        finally:

            async def _roll_back_and_close() -> None:
                await session.close()
                await transaction.rollback()
                await connection.close()
                await engine.dispose()

            portal.call(_roll_back_and_close)


async def _flush_user_changes(user: User) -> None:
    session = async_object_session(user)
    assert session is not None
    await session.flush()


async def _set_user_permissions(user: User, permissions: dict[str, list[str]]) -> None:
    user.permissions = permissions
    await _flush_user_changes(user)


def _insert_ks_state_staff(
    insert_user: Callable[..., User], email: str, permissions: dict[str, list[str]]
) -> User:
    return insert_user(email, role='state_staff', state_code='KS', permissions=permissions)


def _forbidden_response_body(detail: str) -> dict[str, object]:
    return {'code': ErrorCode.Forbidden, 'details': [detail]}


def test_a_route_requiring_no_permission_returns_200_to_any_active_user(
    client_and_insert_user, pa_auth_header
):
    client, insert_user = client_and_insert_user
    insert_user('pa@example.com', role='licensee')

    response = client.get('/signed-in', headers=pa_auth_header('pa@example.com'))

    assert (response.status_code, response.json()) == (200, {'email': 'pa@example.com'})


@pytest.mark.parametrize('path_state', ['KS', 'ks'])
def test_state_staff_with_the_write_grant_in_the_path_state_get_200_in_either_case(
    client_and_insert_user, auth_header, path_state
):
    client, insert_user = client_and_insert_user
    _insert_ks_state_staff(insert_user, 'staff@example.com', {'KS': ['write']})

    response = client.get(f'/states/{path_state}/write', headers=auth_header('staff@example.com'))

    assert (response.status_code, response.json()) == (200, {'state': path_state})


@pytest.mark.parametrize(
    ('permissions', 'path', 'detail'),
    [
        pytest.param(
            {'KS': ['write']},
            '/states/NE/write',
            'You have no access to NE',
            id='grant_in_ks_but_path_names_ne',
        ),
        pytest.param(
            {'KS': ['read_private']},
            '/states/KS/write',
            'You need the write permission',
            id='a_different_grant_in_ks',
        ),
        pytest.param(
            {'NE': ['write']},
            '/states/KS/write',
            'You need the write permission',
            id='write_grant_only_in_ne',
        ),
        pytest.param(
            {'KS': ['not_a_permission']},
            '/states/KS/write',
            'You need the write permission',
            id='a_grant_that_is_not_a_permission',
        ),
    ],
)
def test_ks_state_staff_without_the_write_grant_in_the_path_state_get_403(
    client_and_insert_user, auth_header, permissions, path, detail
):
    client, insert_user = client_and_insert_user
    _insert_ks_state_staff(insert_user, 'staff@example.com', permissions)

    response = client.get(path, headers=auth_header('staff@example.com'))

    assert (response.status_code, response.json()) == (403, _forbidden_response_body(detail))


@pytest.mark.parametrize(
    ('permissions', 'expected_status', 'expected_body'),
    [
        pytest.param({'KS': ['write']}, 200, {'ok': 'yes'}, id='write_grant_in_ks'),
        pytest.param(
            {'NE': ['write']},
            403,
            _forbidden_response_body('You need the write permission'),
            id='write_grant_only_in_ne',
        ),
    ],
)
def test_a_route_with_no_state_in_its_path_returns_200_only_with_the_grant_in_the_callers_own_state(
    client_and_insert_user, auth_header, permissions, expected_status, expected_body
):
    client, insert_user = client_and_insert_user
    _insert_ks_state_staff(insert_user, 'staff@example.com', permissions)

    response = client.get('/own-state/write', headers=auth_header('staff@example.com'))

    assert (response.status_code, response.json()) == (expected_status, expected_body)


def test_a_caller_with_no_grants_gets_403_naming_the_permission_needed(
    client_and_insert_user, auth_header
):
    client, insert_user = client_and_insert_user
    _insert_ks_state_staff(insert_user, 'staff@example.com', {})

    response = client.get('/states/KS/write', headers=auth_header('staff@example.com'))

    assert response.status_code == 403
    assert response.json() == {
        'code': ErrorCode.Forbidden,
        'details': ['You need the write permission'],
    }


def test_ks_state_staff_with_the_read_private_grant_in_ks_get_200_on_its_private_route(
    client_and_insert_user, auth_header
):
    client, insert_user = client_and_insert_user
    _insert_ks_state_staff(insert_user, 'staff@example.com', {'KS': ['read_private']})

    response = client.get('/states/KS/private', headers=auth_header('staff@example.com'))

    assert (response.status_code, response.json()) == (200, {'state': 'KS'})


@pytest.mark.parametrize('role', ['compact_admin', 'admin'])
def test_a_commission_user_gets_403_on_a_state_route_even_with_a_grant_under_that_state(
    client_and_insert_user, auth_header, role
):
    """Commission users work for no state, so a grant stored under a state code does not count for them."""
    client, insert_user = client_and_insert_user
    insert_user('commission@example.com', role=role, permissions={'KS': ['read_private']})

    response = client.get('/states/KS/private', headers=auth_header('commission@example.com'))

    assert response.status_code == 403
    assert response.json() == {'code': ErrorCode.Forbidden, 'details': ['You have no access to KS']}


@pytest.mark.parametrize(
    ('permissions', 'expected_status', 'expected_body'),
    [
        pytest.param({'MO': ['read_private']}, 200, {'state': 'MO'}, id='read_private_grant_in_mo'),
        pytest.param({}, 403, _forbidden_response_body('You have no access to MO'), id='no_grants'),
        pytest.param(
            {'MO': ['not_a_permission']},
            403,
            _forbidden_response_body('You have no access to MO'),
            id='a_grant_in_mo_that_is_not_a_permission',
        ),
        pytest.param(
            # read_general comes with the role and cannot be granted in a state.
            {'MO': ['read_general']},
            403,
            _forbidden_response_body('You have no access to MO'),
            id='a_grant_in_mo_that_only_a_role_gives',
        ),
    ],
)
def test_ks_state_staff_get_200_on_a_mo_route_only_with_a_grant_in_mo(
    client_and_insert_user, auth_header, permissions, expected_status, expected_body
):
    client, insert_user = client_and_insert_user
    _insert_ks_state_staff(insert_user, 'staff@example.com', permissions)

    response = client.get('/states/MO/private', headers=auth_header('staff@example.com'))

    assert (response.status_code, response.json()) == (expected_status, expected_body)


@pytest.mark.parametrize(
    ('role', 'permissions', 'expected_status', 'expected_body'),
    [
        pytest.param(
            'compact_admin',
            {COMMISSION_GRANTS_KEY: ['read_ssn']},
            200,
            {'ok': 'yes'},
            id='compact_admin_with_the_commission_grant',
        ),
        pytest.param(
            'compact_admin',
            {},
            403,
            _forbidden_response_body('You need the read_ssn permission'),
            id='compact_admin_with_no_grants',
        ),
        pytest.param(
            'compact_admin',
            {'KS': ['read_ssn']},
            403,
            _forbidden_response_body('You need the read_ssn permission'),
            id='compact_admin_with_the_grant_under_a_state',
        ),
        pytest.param(
            'admin',
            {COMMISSION_GRANTS_KEY: ['read_ssn']},
            403,
            _forbidden_response_body('You need the read_ssn permission'),
            id='admin_with_the_commission_grant',
        ),
        pytest.param(
            'licensee',
            {COMMISSION_GRANTS_KEY: ['read_ssn']},
            403,
            _forbidden_response_body('You need the compact_admin permission'),
            id='licensee_with_the_commission_grant',
        ),
    ],
)
def test_the_commission_ssn_route_returns_200_only_to_a_compact_admin_holding_the_commission_grant(
    client_and_insert_user, auth_header, role, permissions, expected_status, expected_body
):
    """A Commission user's grants are stored under ``COMMISSION_GRANTS_KEY`` in place of a state code, and only a compact_admin may hold one."""
    client, insert_user = client_and_insert_user
    insert_user('commission@example.com', role=role, permissions=permissions)

    response = client.get(
        '/commission/ssn', headers=auth_header('commission@example.com', get_pool_for_role(role))
    )

    assert (response.status_code, response.json()) == (expected_status, expected_body)


def test_a_state_route_called_with_the_commission_key_as_its_state_returns_403(
    client_and_insert_user, auth_header
):
    """``COMMISSION_GRANTS_KEY`` is not a state code, so a grant under it opens no state's routes."""
    client, insert_user = client_and_insert_user
    insert_user(
        'commission@example.com',
        role='compact_admin',
        permissions={COMMISSION_GRANTS_KEY: ['read_ssn']},
    )

    response = client.get(
        f'/states/{COMMISSION_GRANTS_KEY}/private', headers=auth_header('commission@example.com')
    )

    assert (response.status_code, response.json()) == (
        403,
        _forbidden_response_body(f'You have no access to {COMMISSION_GRANTS_KEY}'),
    )


@pytest.mark.parametrize(
    ('granted', 'path', 'permission_still_needed'),
    [
        pytest.param(
            'compact_admin',
            '/commission/ssn',
            'compact_admin',
            id='compact_admin_granted_on_the_commission_route',
        ),
        pytest.param(
            'system_admin',
            '/commission/ssn',
            'compact_admin',
            id='system_admin_granted_on_the_commission_route',
        ),
        pytest.param(
            'manage_own_record',
            '/commission/ssn',
            'compact_admin',
            id='manage_own_record_granted_on_the_commission_route',
        ),
        pytest.param(
            'manage_own_record',
            '/me/record',
            'manage_own_record',
            id='manage_own_record_granted_on_the_own_record_route',
        ),
    ],
)
def test_a_permission_that_only_a_role_gives_is_ignored_when_granted_to_state_staff_and_returns_403(
    client_and_insert_user, auth_header, granted, path, permission_still_needed
):
    client, insert_user = client_and_insert_user
    _insert_ks_state_staff(insert_user, 'staff@example.com', {'KS': [granted]})

    response = client.get(path, headers=auth_header('staff@example.com'))

    assert (response.status_code, response.json()) == (
        403,
        _forbidden_response_body(f'You need the {permission_still_needed} permission'),
    )


def test_a_permission_change_takes_effect_on_the_next_request(client_and_insert_user, auth_header):
    client, insert_user = client_and_insert_user
    ks_state_staff = _insert_ks_state_staff(insert_user, 'staff@example.com', {})
    headers = auth_header('staff@example.com')
    needs_write = (403, _forbidden_response_body('You need the write permission'))
    response = client.get('/states/KS/write', headers=headers)
    assert (response.status_code, response.json()) == needs_write

    run_on_app_event_loop(client, partial(_set_user_permissions, ks_state_staff, {'KS': ['write']}))
    response = client.get('/states/KS/write', headers=headers)
    assert (response.status_code, response.json()) == (200, {'state': 'KS'})

    run_on_app_event_loop(client, partial(_set_user_permissions, ks_state_staff, {}))
    response = client.get('/states/KS/write', headers=headers)
    assert (response.status_code, response.json()) == needs_write


def test_a_deactivated_user_gets_403_on_the_next_request(client_and_insert_user, auth_header):
    client, insert_user = client_and_insert_user
    ks_state_staff = _insert_ks_state_staff(insert_user, 'staff@example.com', {'KS': ['write']})
    headers = auth_header('staff@example.com')
    assert client.get('/states/KS/write', headers=headers).status_code == 200

    ks_state_staff.is_active = False
    run_on_app_event_loop(client, partial(_flush_user_changes, ks_state_staff))
    response = client.get('/states/KS/write', headers=headers)

    assert response.status_code == 403
    assert response.json() == {'code': ErrorCode.UserInactive, 'details': ['User is inactive']}


def test_the_own_record_route_returns_200_to_a_licensee_and_403_to_state_staff(
    client_and_insert_user, auth_header, pa_auth_header
):
    client, insert_user = client_and_insert_user
    insert_user('pa@example.com', role='licensee')
    _insert_ks_state_staff(insert_user, 'staff@example.com', {'KS': ['write', 'admin']})

    as_licensee = client.get('/me/record', headers=pa_auth_header('pa@example.com'))
    as_staff = client.get('/me/record', headers=auth_header('staff@example.com'))

    assert (as_licensee.status_code, as_licensee.json()) == (200, {'ok': 'yes'})
    assert (as_staff.status_code, as_staff.json()) == (
        403,
        _forbidden_response_body('You need the manage_own_record permission'),
    )


def test_a_signed_in_caller_with_no_user_record_gets_403_user_not_found(
    client_and_insert_user, auth_header
):
    """The token proves the email is the caller's own, so this answer tells them about no account but theirs."""
    client, _ = client_and_insert_user

    response = client.get('/signed-in', headers=auth_header('nobody@example.com'))

    assert response.status_code == 403
    assert response.json() == {'code': ErrorCode.UserNotFound, 'details': ['User not found']}


def test_a_public_route_returns_200_without_a_token(client_and_insert_user):
    client, _ = client_and_insert_user

    response = client.get('/open')

    assert (response.status_code, response.json()) == (200, {'ok': 'yes'})


# A role missing from either table would fail with a KeyError on that role's first request.
def test_role_permissions_has_an_entry_for_every_role():
    assert set(ROLE_PERMISSIONS) == set(Role)


def test_grantable_permissions_has_an_entry_for_every_role():
    assert set(GRANTABLE_PERMISSIONS) == set(Role)


def test_get_route_access_returns_each_routes_declaration_or_none_without_one():
    access = {
        route.path: get_route_access(route)
        for route in iter_route_contexts(_build_test_app().routes)
        if isinstance(route.original_route, APIRoute)
        and not route.original_route.path.startswith('/matrix')
    }

    assert access == {
        '/signed-in': RouteAccess(signed_in=True),
        '/states/{state_code}/write': RouteAccess(
            signed_in=True, permission=Permission.WRITE, state_param='state_code'
        ),
        '/states/{state_code}/private': RouteAccess(
            signed_in=True, permission=Permission.READ_PRIVATE, state_param='state_code'
        ),
        '/own-state/write': RouteAccess(signed_in=True, permission=Permission.WRITE),
        '/me/record': RouteAccess(signed_in=True, permission=Permission.MANAGE_OWN_RECORD),
        # A route that declares two permissions reports the first.
        '/commission/ssn': RouteAccess(signed_in=True, permission=Permission.COMPACT_ADMIN),
        '/open': RouteAccess(signed_in=False),
        # Declared by a dependency of the route's own dependency.
        '/nested': RouteAccess(signed_in=True, permission=Permission.WRITE),
        '/undeclared': None,
    }


# The tests below hold require() and public() to the permission matrix, the table in
# engineering/docs/roles-and-permissions.md that says which role may call which routes. They
# read the document so that it cannot say one thing while the code does another.


def _build_matrix_route_path(row: MatrixRow, state: str = 'KS') -> str:
    return f'/matrix/{row.index}' + (f'/states/{state}' if row.namespace == '/states' else '')


def _build_matrix_router() -> APIRouter:
    """Build one route for each row of the permission matrix, declaring the access the row names."""
    matrix = APIRouter()
    for row in PERMISSION_MATRIX:
        if row.declares == ('public',):
            dependencies = [public()]
        elif row.declares == ('require',):
            dependencies = [require()]
        else:
            state_param = 'state_code' if row.namespace == '/states' else None
            dependencies = [require(Permission(p), state_param=state_param) for p in row.declares]
        matrix.add_api_route(
            _build_matrix_route_path(row, '{state_code}'),
            open_route,
            name=f'Matrix row {row.index}',
            description=row.family,
            dependencies=dependencies,
        )
    return matrix


# The key each matrix case stores the caller's grants under: Kansas for the two state roles, and
# COMMISSION_GRANTS_KEY for the roles that work for no state (ADR-0021).
_GRANT_KEY_BY_ROLE = {
    Role.LICENSEE: COMMISSION_GRANTS_KEY,
    Role.STATE_STAFF: 'KS',
    Role.STATE_ADMIN: 'KS',
    Role.COMPACT_ADMIN: COMMISSION_GRANTS_KEY,
    Role.ADMIN: COMMISSION_GRANTS_KEY,
}

# Two of the texts a role's cell of the matrix can hold: the role may call the row's routes only
# when granted the row's permission, or may never call them. Any other text means the role may.
_CELL_ALLOWED_ONLY_WITH_THE_GRANT = 'grant'
_CELL_NEVER_ALLOWED = '—'


@dataclass(frozen=True)
class MatrixCase:
    """One role's cell in one row of the permission matrix: the grants the caller holds and the status the row's route must answer."""

    test_id: str
    row: MatrixRow
    role: Role
    permissions: dict[str, list[str]]
    expected_status: int


def _build_matrix_cases() -> list[MatrixCase]:
    """Return a case for each cell of the permission matrix, and two for a cell that says the role needs a grant: one with it and one without."""
    cases = []
    for row in PERMISSION_MATRIX:
        for role, cell in row.cells.items():
            label = f'{row.index}-{role}'
            permissions = [p for p in row.declares if p in set(Permission)]
            granted = {_GRANT_KEY_BY_ROLE[role]: permissions}
            if cell == _CELL_ALLOWED_ONLY_WITH_THE_GRANT:
                cases.append(MatrixCase(f'{label}-granted', row, role, granted, 200))
                cases.append(MatrixCase(f'{label}-not-granted', row, role, {}, 403))
            elif cell == _CELL_NEVER_ALLOWED:
                # Refused even holding every grant the row names.
                cases.append(MatrixCase(label, row, role, granted, 403))
            else:
                cases.append(MatrixCase(label, row, role, {}, 200))
    return cases


@pytest.mark.parametrize('case', _build_matrix_cases(), ids=lambda case: case.test_id)
def test_each_role_gets_the_status_its_cell_of_the_permission_matrix_says(
    client_and_insert_user, auth_header, case
):
    client, insert_user = client_and_insert_user
    state_code = 'KS' if case.role in (Role.STATE_STAFF, Role.STATE_ADMIN) else None
    insert_user(
        'caller@example.com', role=case.role, state_code=state_code, permissions=case.permissions
    )
    headers = auth_header('caller@example.com', get_pool_for_role(case.role))

    response = client.get(_build_matrix_route_path(case.row), headers=headers)
    if case.expected_status == 200:
        assert (response.status_code, response.json()) == (200, {'ok': 'yes'})
    else:
        # The message differs with the check that refused the caller. The tests above assert each
        # message; this one asserts that the refusal is a 403 FORBIDDEN and nothing else.
        assert (response.status_code, set(response.json()), response.json()['code']) == (
            403,
            {'code', 'details'},
            ErrorCode.Forbidden,
        )
    if case.row.namespace == '/states':
        # No case gives the caller a grant in MO, so every role is refused there.
        response_in_mo = client.get(_build_matrix_route_path(case.row, 'MO'), headers=headers)
        assert (response_in_mo.status_code, response_in_mo.json()) == (
            403,
            _forbidden_response_body('You have no access to MO'),
        )


def test_each_public_row_of_the_permission_matrix_returns_200_without_a_token(
    client_and_insert_user,
):
    client, _ = client_and_insert_user

    for row in PERMISSION_MATRIX:
        if row.declares == ('public',):
            response = client.get(_build_matrix_route_path(row))
            assert (response.status_code, response.json()) == (200, {'ok': 'yes'})
