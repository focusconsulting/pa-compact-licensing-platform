import base64
import os
import uuid
from collections.abc import AsyncGenerator, Callable, Generator
from datetime import date
from unittest.mock import patch

import httpx
import jwt
import pytest
import stripe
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
from licensing_api.config import Settings, UserPool, get_settings
from licensing_api.dependencies import get_db_session
from licensing_api.events import Handler
from licensing_api.fsmb import create_fsmb_client
from licensing_api.handlers import build_worker_handlers
from licensing_api.identity import create_identity_provider
from licensing_api.nccpa import create_nccpa_client
from licensing_api.storage import Storage, create_storage
from licensing_api.stripe_payments import StripePayments
from tests.record_guard import RecordGuard
from tests.route_helpers import run_on_app_event_loop, set_state_columns

TEST_SETTINGS = Settings(
    cognito_client_id='test-client-id',
    cognito_user_pool_id='us-east-1_testpool',
    cognito_pa_client_id='test-pa-client-id',
    cognito_pa_user_pool_id='us-east-1_testpapool',
    cognito_require_amr_mfa=True,
)

_MAILDEV_URL = f'http://localhost:{os.environ.get("MAILDEV_UI_PORT", "1080")}'
# The ID of the test signing key: the ``kid`` header of every test token, and of the key in ``jwks``.
TEST_SIGNING_KEY_ID = 'test-key-1'

# What the ``auth_header`` and ``pa_auth_header`` fixtures return: a function that takes an email
# and returns the ``Authorization`` header of a user signed in with it.
type AuthHeaderBuilder = Callable[..., dict[str, str]]


def _encode_integer_as_base64url(number: int) -> str:
    """Encode a number the way a JWKS document writes the parts of an RSA public key."""
    byte_length = (number.bit_length() + 7) // 8
    return base64.urlsafe_b64encode(number.to_bytes(byte_length, 'big')).rstrip(b'=').decode()


@pytest.fixture(scope='module')
def signing_private_key() -> rsa.RSAPrivateKey:
    """The RSA private key that signs the test tokens ``auth_header`` builds."""
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(scope='module')
def jwks(signing_private_key: rsa.RSAPrivateKey) -> dict[str, list[dict[str, str]]]:
    """The public half of the test signing key, in the JSON form Cognito publishes its keys in (a JWKS document)."""
    public_numbers = signing_private_key.public_key().public_numbers()
    return {
        'keys': [
            {
                'kty': 'RSA',
                'use': 'sig',
                'alg': 'RS256',
                'kid': TEST_SIGNING_KEY_ID,
                'n': _encode_integer_as_base64url(public_numbers.n),
                'e': _encode_integer_as_base64url(public_numbers.e),
            }
        ]
    }


@pytest.fixture(scope='module')
def client(jwks) -> Generator[TestClient]:
    """A test client for the app, which uses ``TEST_SETTINGS`` and checks tokens against the test signing key."""
    # dependency_overrides replaces the stored function reference FastAPI holds
    # inside Depends(get_settings), which patch() on the module name cannot reach.
    app.dependency_overrides[get_settings] = lambda: TEST_SETTINGS
    with patch('licensing_api.auth._get_jwks', return_value=jwks):
        with TestClient(app) as test_client:
            yield test_client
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
    """A session factory whose sessions really commit, for code that opens its own transactions, such as the Worker's ``dispatch_events``.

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
    """A session factory for code that opens its own transactions, whose sessions all run inside ``db_session``'s transaction and are rolled back with it.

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
    app's event loop, so a test reads and writes through it with ``run_on_app_event_loop``
    (``tests/route_helpers.py``). A route's commit releases a savepoint inside the outer
    transaction, which is still rolled back. The test fails if a route commits a change to a
    record without emitting an event about it.
    """

    async def _open_session() -> tuple[AsyncConnection, AsyncTransaction, AsyncSession]:
        connection = await app.state.db_engine.connect()
        transaction = await connection.begin()
        session = AsyncSession(
            bind=connection, join_transaction_mode='create_savepoint', expire_on_commit=False
        )
        return connection, transaction, session

    connection, transaction, session = run_on_app_event_loop(client, _open_session)
    guard = RecordGuard(session)

    async def _session_override() -> AsyncGenerator[AsyncSession]:
        yield session

    app.dependency_overrides[get_db_session] = _session_override
    try:
        yield session
    finally:
        app.dependency_overrides.pop(get_db_session, None)

        async def _close_session() -> None:
            await session.close()
            await transaction.rollback()
            await connection.close()

        run_on_app_event_loop(client, _close_session)
    assert not guard.violations, guard.violations


@pytest.fixture(scope='module')
def auth_header(signing_private_key: rsa.RSAPrivateKey) -> AuthHeaderBuilder:
    """Return a function that builds an ``Authorization: Bearer`` header holding a signed ID token for the given email.

    The token's claims are those of a user who signed in to ``pool``, the staff pool unless
    given, with a password and a code from an authenticator app. Keyword arguments to the
    function replace or add claims.
    """

    def _build_auth_header(
        email: str, pool: UserPool = UserPool.STAFF, **claims: object
    ) -> dict[str, str]:
        issuing_pool = TEST_SETTINGS.get_cognito_pool(pool)
        token = jwt.encode(
            {
                'sub': str(uuid.uuid5(uuid.NAMESPACE_URL, email)),
                'email': email,
                'token_use': 'id',
                'email_verified': True,
                # How Cognito lists a sign-in with a password and an authenticator code.
                'amr': ['pwd', 'otp', 'mfa'],
                'aud': issuing_pool.client_id,
                'iss': issuing_pool.issuer,
                **claims,
            },
            signing_private_key,
            algorithm='RS256',
            headers={'kid': TEST_SIGNING_KEY_ID},
        )
        return {'Authorization': f'Bearer {token}'}

    return _build_auth_header


@pytest.fixture(scope='module')
def pa_auth_header(auth_header: AuthHeaderBuilder) -> AuthHeaderBuilder:
    """Return a function that builds the header ``auth_header`` builds, for a PA: the token comes from the PA pool."""

    def _build_pa_auth_header(email: str, **claims: object) -> dict[str, str]:
        return auth_header(email, UserPool.PA, **claims)

    return _build_pa_auth_header


@pytest.fixture(scope='session')
def storage() -> Storage:
    """The documents bucket in RustFS, the local S3-compatible storage service."""
    return create_storage(TEST_SETTINGS)


@pytest.fixture
def maildev() -> Generator[httpx.Client]:
    """An HTTP client for the REST API of maildev, the local mail server, with every email deleted before the test."""
    with httpx.Client(base_url=_MAILDEV_URL) as maildev_client:
        maildev_client.delete('/email/all').raise_for_status()
        yield maildev_client


def get_received_emails(maildev: httpx.Client) -> list[dict]:
    """Return every email maildev has received since the test started, as maildev's REST API describes each one."""
    return maildev.get('/email').raise_for_status().json()


@pytest.fixture
def ks_and_ok_live_members(client: TestClient, route_db_session: AsyncSession) -> None:
    """Make Kansas and Oklahoma live members since 2026-01-01 that can be states of qualifying license."""
    set_state_columns(
        client,
        route_db_session,
        ['KS', 'OK'],
        is_member=True,
        member_effective_on=date(2026, 1, 1),
        is_live=True,
        can_be_qualifying_license_state=True,
    )


@pytest.fixture
def worker_handlers() -> tuple[Handler, ...]:
    """Every handler the Worker runs, built as the Worker builds them but from ``TEST_SETTINGS``.

    Their clients point at the local Cognito, NCCPA and FSMB mocks.
    """
    return build_worker_handlers(
        create_identity_provider(TEST_SETTINGS, UserPool.STAFF),
        create_identity_provider(TEST_SETTINGS, UserPool.PA),
        create_nccpa_client(TEST_SETTINGS),
        create_fsmb_client(TEST_SETTINGS),
    )


@pytest.fixture
def stripe_payments_that_cannot_reach_stripe() -> StripePayments:
    """A payment provider whose every call to Stripe fails to connect, because nothing listens on port 1 of this machine."""
    http_client = stripe.HTTPXClient(timeout=1)
    return StripePayments(
        stripe.StripeClient(
            TEST_SETTINGS.stripe_secret_key,
            base_addresses={'api': 'http://localhost:1'},
            http_client=http_client,
        ),
        http_client,
        TEST_SETTINGS.stripe_webhook_secret,
    )
