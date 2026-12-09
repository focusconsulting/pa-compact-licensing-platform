"""require() and public(), through routes as clients call them (ADR-0009)."""

import uuid
from collections.abc import AsyncGenerator, Callable, Generator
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
from tests.factories import make_user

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
    test_app.dependency_overrides[get_settings] = lambda: TEST_SETTINGS
    return test_app


ClientAndAddUser = tuple[TestClient, Callable[..., User]]


@pytest.fixture
def client_and_add_user(client, jwks) -> Generator[ClientAndAddUser]:
    """A client for the test routes above, and a function that adds a user those routes can see.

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

        def add_user(email: str, **fields: object) -> User:
            # The ID that auth_header puts in the token for this email, as if the user had signed in before.
            fields.setdefault('public_id', uuid.uuid5(uuid.NAMESPACE_URL, email))
            return portal.call(partial(make_user, session, email=email, **fields))

        try:
            yield test_client, add_user
        finally:

            async def _roll_back_and_close() -> None:
                await session.close()
                await transaction.rollback()
                await connection.close()
                await engine.dispose()

            portal.call(_roll_back_and_close)


def _add_ks_state_staff(
    add_user: Callable[..., User], email: str, permissions: dict[str, list[str]]
) -> User:
    return add_user(email, role='state_staff', state_code='KS', permissions=permissions)


def _forbidden_body(detail: str) -> dict[str, object]:
    return {'code': ErrorCode.Forbidden, 'details': [detail]}


def test_a_route_requiring_no_permission_returns_200_to_any_active_user(
    client_and_add_user, auth_header
):
    client, add_user = client_and_add_user
    add_user('pa@example.com', role='licensee')

    response = client.get('/signed-in', headers=auth_header('pa@example.com'))

    assert (response.status_code, response.json()) == (200, {'email': 'pa@example.com'})


@pytest.mark.parametrize('path_state', ['KS', 'ks'])
def test_state_staff_with_the_write_grant_in_the_path_state_get_200_in_either_case(
    client_and_add_user, auth_header, path_state
):
    client, add_user = client_and_add_user
    _add_ks_state_staff(add_user, 'staff@example.com', {'KS': ['write']})

    response = client.get(f'/states/{path_state}/write', headers=auth_header('staff@example.com'))

    assert (response.status_code, response.json()) == (200, {'state': path_state})


@pytest.mark.parametrize(
    ('permissions', 'path'),
    [
        pytest.param({'KS': ['write']}, '/states/NE/write', id='grant_in_ks_but_path_names_ne'),
        pytest.param({'KS': ['read_private']}, '/states/KS/write', id='a_different_grant_in_ks'),
        pytest.param({'NE': ['write']}, '/states/KS/write', id='write_grant_only_in_ne'),
        pytest.param(
            {'KS': ['not_a_permission']},
            '/states/KS/write',
            id='a_grant_that_is_not_a_permission',
        ),
    ],
)
def test_ks_state_staff_without_the_write_grant_in_the_path_state_get_403(
    client_and_add_user, auth_header, permissions, path
):
    client, add_user = client_and_add_user
    _add_ks_state_staff(add_user, 'staff@example.com', permissions)

    response = client.get(path, headers=auth_header('staff@example.com'))

    assert (response.status_code, response.json()) == (
        403,
        _forbidden_body('You need the write permission'),
    )


@pytest.mark.parametrize(
    ('permissions', 'expected_status', 'expected_body'),
    [
        pytest.param({'KS': ['write']}, 200, {'ok': 'yes'}, id='write_grant_in_ks'),
        pytest.param(
            {'NE': ['write']},
            403,
            _forbidden_body('You need the write permission'),
            id='write_grant_only_in_ne',
        ),
    ],
)
def test_a_route_with_no_state_in_its_path_returns_200_only_with_the_grant_in_the_callers_own_state(
    client_and_add_user, auth_header, permissions, expected_status, expected_body
):
    client, add_user = client_and_add_user
    _add_ks_state_staff(add_user, 'staff@example.com', permissions)

    response = client.get('/own-state/write', headers=auth_header('staff@example.com'))

    assert (response.status_code, response.json()) == (expected_status, expected_body)


def test_a_caller_with_no_grants_gets_403_naming_the_permission_needed(
    client_and_add_user, auth_header
):
    client, add_user = client_and_add_user
    _add_ks_state_staff(add_user, 'staff@example.com', {})

    response = client.get('/states/KS/write', headers=auth_header('staff@example.com'))

    assert response.status_code == 403
    assert response.json() == {
        'code': ErrorCode.Forbidden,
        'details': ['You need the write permission'],
    }


def test_ks_state_staff_with_the_read_private_grant_in_ks_get_200_on_its_private_route(
    client_and_add_user, auth_header
):
    client, add_user = client_and_add_user
    _add_ks_state_staff(add_user, 'staff@example.com', {'KS': ['read_private']})

    response = client.get('/states/KS/private', headers=auth_header('staff@example.com'))

    assert (response.status_code, response.json()) == (200, {'state': 'KS'})


def test_a_compact_admin_gets_200_on_any_states_private_route_and_403_on_a_states_write_route(
    client_and_add_user, auth_header
):
    """The compact_admin role holds read_private in every state, and write in none."""
    client, add_user = client_and_add_user
    add_user('commission@example.com', role='compact_admin')
    headers = auth_header('commission@example.com')

    private_in_ks = client.get('/states/KS/private', headers=headers)
    private_in_ne = client.get('/states/NE/private', headers=headers)
    write_in_ks = client.get('/states/KS/write', headers=headers)

    assert (private_in_ks.status_code, private_in_ks.json()) == (200, {'state': 'KS'})
    assert (private_in_ne.status_code, private_in_ne.json()) == (200, {'state': 'NE'})
    assert (write_in_ks.status_code, write_in_ks.json()) == (
        403,
        _forbidden_body('You need the write permission'),
    )


def test_the_own_record_route_returns_200_to_a_licensee_and_403_to_state_staff(
    client_and_add_user, auth_header
):
    client, add_user = client_and_add_user
    add_user('pa@example.com', role='licensee')
    _add_ks_state_staff(add_user, 'staff@example.com', {'KS': ['write', 'admin']})

    as_licensee = client.get('/me/record', headers=auth_header('pa@example.com'))
    as_staff = client.get('/me/record', headers=auth_header('staff@example.com'))

    assert (as_licensee.status_code, as_licensee.json()) == (200, {'ok': 'yes'})
    assert (as_staff.status_code, as_staff.json()) == (
        403,
        _forbidden_body('You need the manage_own_record permission'),
    )


def test_a_signed_in_caller_with_no_user_record_gets_403_user_not_found(
    client_and_add_user, auth_header
):
    """The token proves the email is the caller's own, so this answer tells them about no account but theirs."""
    client, _ = client_and_add_user

    response = client.get('/signed-in', headers=auth_header('nobody@example.com'))

    assert response.status_code == 403
    assert response.json() == {'code': ErrorCode.UserNotFound, 'details': ['User not found']}


def test_a_public_route_returns_200_without_a_token(client_and_add_user):
    client, _ = client_and_add_user

    response = client.get('/open')

    assert (response.status_code, response.json()) == (200, {'ok': 'yes'})


# A role missing from the table would fail with a KeyError on that role's first request.
def test_role_permissions_has_an_entry_for_every_role():
    assert set(ROLE_PERMISSIONS) == set(Role)


def test_get_route_access_returns_each_routes_declaration_or_none_without_one():
    access = {
        route.path: get_route_access(route)
        for route in iter_route_contexts(_build_test_app().routes)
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
        '/open': RouteAccess(signed_in=False),
        # Declared by a dependency of the route's own dependency.
        '/nested': RouteAccess(signed_in=True, permission=Permission.WRITE),
        '/undeclared': None,
    }
