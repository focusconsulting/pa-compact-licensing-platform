import base64
import os
import uuid
from collections.abc import AsyncGenerator, Callable, Generator
from unittest.mock import patch

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncConnection,
    AsyncSession,
    AsyncTransaction,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from licensing_api.__main__ import app
from licensing_api.config import Settings, get_settings
from licensing_api.dependencies import get_db_session
from licensing_api.storage import Storage, create_storage
from tests.record_guard import RecordGuard

TEST_SETTINGS = Settings(
    cognito_client_id='test-client-id',
    cognito_user_pool_id='us-east-1_testpool',
    cognito_require_mfa=True,
)

_TEST_CLIENT_ID = 'test-client-id'
_MAILDEV = f'http://localhost:{os.environ.get("MAILDEV_UI_PORT", "1080")}'
_TEST_KID = 'test-key-1'


def _int_to_base64url(n: int) -> str:
    length = (n.bit_length() + 7) // 8
    return base64.urlsafe_b64encode(n.to_bytes(length, 'big')).rstrip(b'=').decode()


@pytest.fixture(scope='module')
def _private_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(scope='module')
def jwks(_private_key):
    pub = _private_key.public_key().public_numbers()
    return {
        'keys': [
            {
                'kty': 'RSA',
                'use': 'sig',
                'alg': 'RS256',
                'kid': _TEST_KID,
                'n': _int_to_base64url(pub.n),
                'e': _int_to_base64url(pub.e),
            }
        ]
    }


@pytest.fixture(scope='module')
def client(jwks):
    # dependency_overrides replaces the stored function reference FastAPI holds
    # inside Depends(get_settings), which patch() on the module name cannot reach.
    app.dependency_overrides[get_settings] = lambda: TEST_SETTINGS
    with patch('licensing_api.auth._get_jwks', return_value=jwks):
        with TestClient(app) as c:
            yield c
    app.dependency_overrides.clear()


@pytest.fixture
async def db_session(client) -> AsyncGenerator[AsyncSession]:
    """A session whose work is rolled back when the test ends, so tests never see each other's rows.

    Depends on ``client`` so the app's lifespan has applied the migrations. Code
    under test may commit: with ``create_savepoint`` a commit releases a
    savepoint inside the outer transaction, which is still rolled back.
    """
    engine = create_async_engine(TEST_SETTINGS.db_url, poolclass=NullPool)
    async with engine.connect() as connection:
        transaction = await connection.begin()
        session = AsyncSession(
            bind=connection, join_transaction_mode='create_savepoint', expire_on_commit=False
        )
        try:
            yield session
        finally:
            await session.close()
            await transaction.rollback()
    await engine.dispose()


# Tables the Worker's code writes in its own transactions, in the order their rows are deleted.
_WORKER_TABLES = ('notifications', 'domain_event_deliveries', 'domain_events')
# Emptied before the test as well as after: `just job` fills them in the shared local database.
_JOB_TABLES = ('job_runs',)


@pytest.fixture
async def committed_sessions(client) -> AsyncGenerator[async_sessionmaker[AsyncSession]]:
    """Sessions that really commit, for code that opens its own transactions, such as the dispatcher.

    Every Worker-table and job-table row the test leaves is deleted afterwards.
    A test that commits rows to any other table must delete them itself.
    """
    # Pooled, as the Worker's engine is, so timings are realistic.
    engine = create_async_engine(TEST_SETTINGS.db_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session, session.begin():
        for table in _JOB_TABLES:
            await session.execute(text(f'DELETE FROM {table}'))
        # Raw SQL: these tables are listed by name, and the ORM has nothing to add to a bulk delete.
        leftovers = {
            table: (await session.execute(text(f'SELECT count(*) FROM {table}'))).scalar_one()
            for table in _WORKER_TABLES
        }
    assert not any(leftovers.values()), f'Rows left by an earlier test: {leftovers}'
    try:
        yield factory
    finally:
        async with factory() as session, session.begin():
            for table in (*_JOB_TABLES, *_WORKER_TABLES):
                await session.execute(text(f'DELETE FROM {table}'))
        await engine.dispose()


@pytest.fixture
def rolled_back_sessions(db_session) -> async_sessionmaker[AsyncSession]:
    """Sessions for code that opens its own transactions, inside ``db_session``'s rolled-back one.

    Use instead of ``committed_sessions`` when the code writes history, which is append-only
    and so could not be cleaned up. Every session shares one connection, so row locks never
    block each other here.
    """
    return async_sessionmaker(
        bind=db_session.bind, join_transaction_mode='create_savepoint', expire_on_commit=False
    )


@pytest.fixture
def route_db_session(client) -> Generator[AsyncSession]:
    """Gives every route in the test one session whose work is rolled back when the test ends.

    Use it for any test that calls a route which writes. The session lives on the
    app's event loop, so read it in the test through ``client.portal.call``. A
    route's commit releases a savepoint inside the outer transaction, which is
    still rolled back. The test fails if a route commits a change without an event.
    """

    async def _open() -> tuple[AsyncConnection, AsyncTransaction, AsyncSession]:
        connection = await app.state.db_engine.connect()
        transaction = await connection.begin()
        session = AsyncSession(
            bind=connection, join_transaction_mode='create_savepoint', expire_on_commit=False
        )
        return connection, transaction, session

    connection, transaction, session = client.portal.call(_open)
    guard = RecordGuard(session)

    async def _session_override() -> AsyncGenerator[AsyncSession]:
        yield session

    app.dependency_overrides[get_db_session] = _session_override
    try:
        yield session
    finally:
        app.dependency_overrides.pop(get_db_session, None)

        async def _close() -> None:
            await session.close()
            await transaction.rollback()
            await connection.close()

        client.portal.call(_close)
    assert not guard.violations, guard.violations


@pytest.fixture(scope='module')
def auth_header(_private_key) -> Callable[..., dict]:
    """Returns a helper that builds a signed Authorization Bearer header for the given email, after a TOTP sign-in unless ``claims`` replace any."""

    def _make(email: str, **claims: object) -> dict:
        token = jwt.encode(
            {
                'sub': str(uuid.uuid5(uuid.NAMESPACE_URL, email)),
                'email': email,
                'token_use': 'id',
                'email_verified': True,
                'amr': ['pwd', 'otp', 'mfa'],
                'aud': _TEST_CLIENT_ID,
                'iss': TEST_SETTINGS.cognito_issuer,
                **claims,
            },
            _private_key,
            algorithm='RS256',
            headers={'kid': _TEST_KID},
        )
        return {'Authorization': f'Bearer {token}'}

    return _make


@pytest.fixture(scope='session')
def storage() -> Storage:
    """The documents bucket in RustFS."""
    return create_storage(TEST_SETTINGS)


@pytest.fixture
def maildev() -> Generator[httpx.Client]:
    """maildev's REST API, emptied before the test."""
    with httpx.Client(base_url=_MAILDEV) as client:
        client.delete('/email/all').raise_for_status()
        yield client


def received_emails(maildev: httpx.Client) -> list[dict]:
    return maildev.get('/email').raise_for_status().json()
