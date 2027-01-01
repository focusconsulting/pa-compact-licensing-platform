"""Fixtures for the staff command-line tool's tests."""

import time
from collections.abc import Callable
from pathlib import Path

import jwt
import pytest

from staff_cli import session
from staff_cli.settings import Settings


@pytest.fixture(autouse=True)
def session_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Make ``staff login`` save the sign-in under a fresh directory for each test, and return the directory it saves it in."""
    monkeypatch.setenv('XDG_CACHE_HOME', str(tmp_path))
    return tmp_path / 'pa-compact-staff'


@pytest.fixture
def build_test_signed_id_token() -> Callable[..., str]:
    """Return a function that builds an ID token for ``ops@example.com`` that expires ``seconds_left`` from now.

    The test signs the token with its own key, not Cognito's. The tool reads a saved token's
    claims without checking its signature, so any key will do.
    """

    def _build_id_token_expiring_in(seconds_left: int = 3600) -> str:
        claims = {'email': 'ops@example.com', 'exp': int(time.time()) + seconds_left}
        return jwt.encode(claims, 'a-test-key-that-is-long-enough-for-hs256', algorithm='HS256')

    return _build_id_token_expiring_in


@pytest.fixture
def save_sign_in() -> Callable[[str], None]:
    """Return a function that saves an ID token as ``staff login`` does, without the prompts."""

    def _save_id_token_as_the_sign_in(id_token: str) -> None:
        session.sign_in_and_save(Settings(), lambda settings: id_token)

    return _save_id_token_as_the_sign_in
