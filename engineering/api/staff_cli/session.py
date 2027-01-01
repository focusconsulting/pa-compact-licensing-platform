"""Keeps the person running the tool signed in between commands, from ``staff login`` until their ID token expires.

The token is saved in a file only that person can read, one file per Cognito user pool, so a local
sign-in and a staging one are kept apart. Cognito also issues a refresh token, which is not saved:
it would let anyone who copied the file act as that person for 12 hours, where the ID token stops
working 10 minutes after sign-in. Both lifetimes are set on the staff user pool's app client.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import jwt

from staff_cli.settings import Settings
from staff_cli.sign_in import SignInError

# A saved token this close to expiring is not used, so it cannot expire while a command runs.
_EXPIRY_MARGIN_SECONDS = 60


_LOG_IN_FIRST_MESSAGE = (
    'You are not signed in, or your sign-in has expired. Run `just staff login` first, '
    'or `just env=<environment> staff login` for a deployed environment.'
)


def load_saved_id_token(settings: Settings) -> str:
    """Read the ID token ``staff login`` saved for the user pool in ``settings``, and return it.

    Raises ``SignInError`` when there is none, or when it has expired or is about to.
    """
    try:
        id_token = _get_session_file_path(settings).read_text().strip()
    except FileNotFoundError:
        raise SignInError(_LOG_IN_FIRST_MESSAGE) from None
    if not _is_id_token_unexpired(id_token):
        raise SignInError(_LOG_IN_FIRST_MESSAGE)
    return id_token


def sign_in_and_save(settings: Settings, sign_in: Callable[[Settings], str]) -> str:
    """Sign in afresh, replacing any saved token, and return the new ID token."""
    id_token = sign_in(settings)
    _save_id_token(_get_session_file_path(settings), id_token)
    return id_token


def delete_saved_sign_in(settings: Settings) -> bool:
    """Delete the saved token. Returns whether there was one."""
    session_file = _get_session_file_path(settings)
    existed = session_file.exists()
    session_file.unlink(missing_ok=True)
    return existed


def describe_sign_in(id_token: str) -> str:
    """Describe whom ``id_token`` signs in, and until when in the local time of the person running the tool."""
    claims = _read_unverified_claims(id_token)
    until = datetime.fromtimestamp(claims['exp']).strftime('%Y-%m-%d %H:%M')
    return f'Signed in as {claims["email"]} until {until}.'


def _get_session_file_path(settings: Settings) -> Path:
    """Return the path of the file that holds the saved token for the user pool in ``settings``."""
    cache = os.environ.get('XDG_CACHE_HOME') or Path.home() / '.cache'
    return Path(cache) / 'pa-compact-staff' / f'{settings.cognito_user_pool_id}.token'


def _save_id_token(session_file: Path, id_token: str) -> None:
    """Write ``id_token`` to ``session_file``, which only the person running the tool can read."""
    session_file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor = os.open(session_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    # os.open sets the mode only on a new file; this also narrows one that already existed.
    os.fchmod(descriptor, 0o600)
    with os.fdopen(descriptor, 'w') as file:
        file.write(id_token)


def _is_id_token_unexpired(id_token: str) -> bool:
    """Return whether ``id_token`` can be read and has more than the expiry margin left."""
    try:
        expires_at = _read_unverified_claims(id_token).get('exp', 0)
    except jwt.PyJWTError:
        return False
    return expires_at > time.time() + _EXPIRY_MARGIN_SECONDS


def _read_unverified_claims(id_token: str) -> dict[str, Any]:
    """Return the claims in ``id_token`` without checking its signature."""
    # The signature is not checked: the claims only decide whether to reuse the token and what to
    # print. The API verifies the token on every request.
    return jwt.decode(id_token, options={'verify_signature': False})
