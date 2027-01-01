from unittest.mock import AsyncMock, MagicMock

import pytest

from licensing_api.__main__ import app
from licensing_api.dependencies import get_db_engine


def test_live_returns_200_with_status_ok(client):
    response = client.get('/api/health/live')

    assert response.status_code == 200
    assert response.json() == {'status': 'ok'}


def test_ready_returns_200_and_reports_a_database_that_answers_as_reachable(client):
    response = client.get('/api/health/ready')

    assert response.status_code == 200
    assert response.json() == {'db': True}


def _build_engine_whose_connection_raises(exc: Exception) -> MagicMock:
    """Build a stand-in database engine that raises ``exc`` when a connection is opened."""
    connection = MagicMock()
    connection.__aenter__ = AsyncMock(side_effect=exc)
    connection.__aexit__ = AsyncMock(return_value=False)
    engine = MagicMock()
    engine.connect.return_value = connection
    return engine


@pytest.fixture()
def unreachable_database(client):
    """Make the app's database engine fail to connect for the length of the test."""
    app.dependency_overrides[get_db_engine] = lambda: _build_engine_whose_connection_raises(
        Exception('DB error')
    )
    yield
    del app.dependency_overrides[get_db_engine]


def test_ready_returns_503_and_reports_an_unreachable_database_as_not_reachable(
    client, unreachable_database
):
    response = client.get('/api/health/ready')

    assert response.status_code == 503
    assert response.json() == {'db': False}
