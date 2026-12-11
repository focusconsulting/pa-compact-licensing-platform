"""Fixtures for the staff command-line tool's tests."""

import time
from collections.abc import Callable

import jwt
import pytest

from staff_cli import session
from staff_cli.settings import Settings


@pytest.fixture(autouse=True)
def session_directory(tmp_path, monkeypatch):
    """Where ``staff login`` saves the sign-in, in a fresh directory for each test."""
    monkeypatch.setenv('XDG_CACHE_HOME', str(tmp_path))
    return tmp_path / 'pa-compact-staff'


@pytest.fixture
def unsigned_id_token() -> Callable[..., str]:
    """Builds an ID token for ``ops@example.com`` that expires ``seconds_left`` from now.

    The tool reads a saved token's claims without checking its signature, so any key will do.
    """

    def _build(seconds_left: int = 3600) -> str:
        claims = {'email': 'ops@example.com', 'exp': int(time.time()) + seconds_left}
        return jwt.encode(claims, 'a-test-key-that-is-long-enough-for-hs256', algorithm='HS256')

    return _build


@pytest.fixture
def save_sign_in() -> Callable[[str], None]:
    """Saves an ID token as ``staff login`` does, without the prompts."""

    def _save(id_token: str) -> None:
        session.sign_in_and_save(Settings(), lambda settings: id_token)

    return _save
