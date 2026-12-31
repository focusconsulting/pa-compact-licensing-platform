"""A small app for tests of require() and public(), and a client for it that can insert users.

The tests in ``tests/test_permissions.py`` and ``tests/docs/test_permission_matrix_statuses.py``
each give it their own routes.
"""

import uuid
from collections.abc import AsyncGenerator, Callable, Generator
from contextlib import contextmanager
from functools import partial
from unittest.mock import patch

from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import (
    AsyncConnection,
    AsyncEngine,
    AsyncSession,
    AsyncTransaction,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from licensing_api.config import get_settings
from licensing_api.dependencies import get_db_session
from licensing_api.errors import (
    AppError,
    ErrorCode,
    app_error_handler,
    http_exception_handler,
    validation_error_handler,
)
from licensing_api.repo.user import User
from tests.conftest import TEST_SETTINGS
from tests.factories import make_user

ClientAndInsertUser = tuple[TestClient, Callable[..., User]]


def build_app_with_routers(*routers: APIRouter) -> FastAPI:
    """Build an app that has the routes of ``routers``, the API's error handlers, and the test settings."""
    test_app = FastAPI()
    # Each ignore below: Starlette types a handler as taking any Exception, and these take one subclass.
    test_app.add_exception_handler(AppError, app_error_handler)  # type: ignore[arg-type]
    test_app.add_exception_handler(HTTPException, http_exception_handler)  # type: ignore[arg-type]
    test_app.add_exception_handler(RequestValidationError, validation_error_handler)  # type: ignore[arg-type]
    for router in routers:
        test_app.include_router(router)
    test_app.dependency_overrides[get_settings] = lambda: TEST_SETTINGS
    return test_app


@contextmanager
def open_client_and_insert_user(
    test_app: FastAPI, jwks: dict[str, list[dict[str, str]]]
) -> Generator[ClientAndInsertUser]:
    """Open a client for ``test_app``, and yield it with a function that inserts a user the app's routes can see.

    ``jwks`` are the keys the app checks a token's signature with. The function takes the user's
    email and any other ``User`` fields. Every user is rolled back on exit.
    """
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


def build_forbidden_response_body(detail: str) -> dict[str, object]:
    """Return the body of a ``403 FORBIDDEN`` whose one detail is ``detail``."""
    return {'code': ErrorCode.Forbidden, 'details': [detail]}
