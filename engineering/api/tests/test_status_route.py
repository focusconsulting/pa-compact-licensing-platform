"""GET /api/admin/status: the system operator sees what the API task is running."""

from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from licensing_api.__main__ import app
from licensing_api.dependencies import get_db_engine
from tests.factories import get_pool_for_role, make_user
from tests.route_helpers import run_on_app_event_loop

_STATUS_ENDPOINT = '/api/admin/status'
_MIGRATIONS_DIRECTORY = Path(__file__).parents[1] / 'db-migrations'


def _insert_user_with_role(
    client: TestClient, session: AsyncSession, role: str, state_code: str | None
) -> str:
    """Insert a user with this role, who works for ``state_code`` or, when it is None, for no state. Return their sign-in email."""

    async def _insert_user() -> str:
        return (await make_user(session, role=role, state_code=state_code)).email

    return run_on_app_event_loop(client, _insert_user)


def test_a_system_admin_reads_the_version_environment_uptime_and_database_status(
    client, auth_header, route_db_session
):
    # The code calls the system operator's role ``admin``.
    system_admin_email = _insert_user_with_role(client, route_db_session, 'admin', state_code=None)

    response = client.get(_STATUS_ENDPOINT, headers=auth_header(system_admin_email))

    assert response.status_code == 200
    status = response.json()['data']
    # Measured while the test runs, so only their form is checked.
    started_at = status.pop('started_at')
    uptime_seconds = status.pop('uptime_seconds')
    latency_ms = status['database'].pop('latency_ms')
    assert datetime.fromisoformat(started_at).utcoffset() == timedelta(0)
    assert uptime_seconds >= 0
    assert latency_ms >= 0
    assert status == {
        # The defaults in Settings, which the tests run with.
        'version': 'dev',
        'environment': 'LOCAL_DEV',
        'database': {
            'reachable': True,
            # The app applies every migration file when it starts, so the newest applied is the
            # newest file in the directory.
            'latest_migration': max(
                migration_file.stem for migration_file in _MIGRATIONS_DIRECTORY.glob('*.sql')
            ),
        },
    }


@pytest.mark.parametrize(
    ('role', 'state_code'),
    [('compact_admin', None), ('state_admin', 'KS'), ('licensee', None)],
    ids=['compact_admin', 'ks_state_admin', 'licensee'],
)
def test_reading_the_status_without_the_system_admin_role_returns_403(
    client, auth_header, route_db_session, role, state_code
):
    email = _insert_user_with_role(client, route_db_session, role, state_code)

    response = client.get(_STATUS_ENDPOINT, headers=auth_header(email, get_pool_for_role(role)))

    assert (response.status_code, response.json()) == (
        403,
        {'code': 'FORBIDDEN', 'details': ['You need the system_admin permission']},
    )


def test_reading_the_status_without_signing_in_returns_401(client):
    response = client.get(_STATUS_ENDPOINT)

    assert (response.status_code, response.json()) == (
        401,
        {'code': 'HTTP_ERROR', 'details': ['Not authenticated']},
    )


def _build_engine_that_cannot_connect() -> MagicMock:
    """Return a stand-in for the database engine whose every connection attempt raises ``OSError``."""
    connection = MagicMock()
    connection.__aenter__ = AsyncMock(side_effect=OSError('connection refused'))
    connection.__aexit__ = AsyncMock(return_value=False)
    engine = MagicMock()
    engine.connect.return_value = connection
    return engine


@pytest.fixture
def database_that_cannot_connect(client):
    """Make the status route's database check fail to connect, while the rest of the app keeps its real database."""
    app.dependency_overrides[get_db_engine] = _build_engine_that_cannot_connect
    yield
    del app.dependency_overrides[get_db_engine]


def test_an_unreachable_database_is_reported_not_reachable(
    client, auth_header, route_db_session, database_that_cannot_connect
):
    # The code calls the system operator's role ``admin``.
    system_admin_email = _insert_user_with_role(client, route_db_session, 'admin', state_code=None)

    response = client.get(_STATUS_ENDPOINT, headers=auth_header(system_admin_email))

    # 200, not an error: the route answers so that the admin can see what is wrong.
    assert response.status_code == 200
    assert response.json()['data']['database'] == {
        'reachable': False,
        'latency_ms': None,
        'latest_migration': None,
    }
