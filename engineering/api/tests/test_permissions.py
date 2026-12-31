"""require() and public(), through routes as clients call them (ADR-0009)."""

from collections.abc import Callable, Generator
from functools import partial
from typing import Annotated

import pytest
from fastapi import APIRouter, Depends
from fastapi.routing import APIRoute, iter_route_contexts
from sqlalchemy.ext.asyncio import async_object_session

from licensing_api.config import Settings, get_settings
from licensing_api.errors import ErrorCode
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
from tests.factories import get_pool_for_role
from tests.permission_test_app import (
    ClientAndInsertUser,
    build_app_with_routers,
    build_forbidden_response_body,
    open_client_and_insert_user,
)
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


@pytest.fixture
def client_and_insert_user(client, jwks) -> Generator[ClientAndInsertUser]:
    """A client for the test routes above, and a function that inserts a user those routes can see.

    The function takes the user's email and any other ``User`` fields. Every user is rolled back
    when the test ends.
    """
    with open_client_and_insert_user(build_app_with_routers(router), jwks) as client_and_inserter:
        yield client_and_inserter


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

    assert (response.status_code, response.json()) == (403, build_forbidden_response_body(detail))


@pytest.mark.parametrize(
    ('permissions', 'expected_status', 'expected_body'),
    [
        pytest.param({'KS': ['write']}, 200, {'ok': 'yes'}, id='write_grant_in_ks'),
        pytest.param(
            {'NE': ['write']},
            403,
            build_forbidden_response_body('You need the write permission'),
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
def test_commission_staff_and_the_system_operator_get_403_on_a_state_route_even_with_a_grant_under_that_state(
    client_and_insert_user, auth_header, role
):
    """Commission staff and the system operator work for no state, so a grant stored under a state code does not count for them."""
    client, insert_user = client_and_insert_user
    insert_user('commission@example.com', role=role, permissions={'KS': ['read_private']})

    response = client.get('/states/KS/private', headers=auth_header('commission@example.com'))

    assert response.status_code == 403
    assert response.json() == {'code': ErrorCode.Forbidden, 'details': ['You have no access to KS']}


@pytest.mark.parametrize(
    ('permissions', 'expected_status', 'expected_body'),
    [
        pytest.param({'MO': ['read_private']}, 200, {'state': 'MO'}, id='read_private_grant_in_mo'),
        pytest.param(
            {}, 403, build_forbidden_response_body('You have no access to MO'), id='no_grants'
        ),
        pytest.param(
            {'MO': ['not_a_permission']},
            403,
            build_forbidden_response_body('You have no access to MO'),
            id='a_grant_in_mo_that_is_not_a_permission',
        ),
        pytest.param(
            # read_general comes with the role and cannot be granted in a state.
            {'MO': ['read_general']},
            403,
            build_forbidden_response_body('You have no access to MO'),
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
            build_forbidden_response_body('You need the read_ssn permission'),
            id='compact_admin_with_no_grants',
        ),
        pytest.param(
            'compact_admin',
            {'KS': ['read_ssn']},
            403,
            build_forbidden_response_body('You need the read_ssn permission'),
            id='compact_admin_with_the_grant_under_a_state',
        ),
        pytest.param(
            'admin',
            {COMMISSION_GRANTS_KEY: ['read_ssn']},
            403,
            build_forbidden_response_body('You need the read_ssn permission'),
            id='admin_with_the_commission_grant',
        ),
        pytest.param(
            'licensee',
            {COMMISSION_GRANTS_KEY: ['read_ssn']},
            403,
            build_forbidden_response_body('You need the compact_admin permission'),
            id='licensee_with_the_commission_grant',
        ),
    ],
)
def test_the_commission_ssn_route_returns_200_only_to_a_compact_admin_holding_the_commission_grant(
    client_and_insert_user, auth_header, role, permissions, expected_status, expected_body
):
    """A Commission staff member's grants are stored under ``COMMISSION_GRANTS_KEY`` in place of a state code, and only a compact_admin may hold one."""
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
        build_forbidden_response_body(f'You have no access to {COMMISSION_GRANTS_KEY}'),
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
        build_forbidden_response_body(f'You need the {permission_still_needed} permission'),
    )


def test_a_permission_change_takes_effect_on_the_next_request(client_and_insert_user, auth_header):
    client, insert_user = client_and_insert_user
    ks_state_staff = _insert_ks_state_staff(insert_user, 'staff@example.com', {})
    headers = auth_header('staff@example.com')
    needs_write = (403, build_forbidden_response_body('You need the write permission'))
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
        build_forbidden_response_body('You need the manage_own_record permission'),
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
        for route in iter_route_contexts(build_app_with_routers(router).routes)
        if isinstance(route.original_route, APIRoute)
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
