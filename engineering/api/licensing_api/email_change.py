"""The code that confirms a PA's new email address: how it is made, stored, and checked."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import timedelta
from uuid import UUID

CODE_LIFETIME = timedelta(minutes=15)
# Wrong codes a request allows; the last one cancels it.
MAX_FAILED_ATTEMPTS = 5
MAX_REQUESTS_PER_HOUR = 5


def generate_code() -> str:
    """Return a random six-digit code, with leading zeros kept."""
    return f'{secrets.randbelow(1_000_000):06d}'


def hash_code(code: str, request_public_id: UUID) -> str:
    """Return the hash stored for ``code`` on one request. The request's ID is mixed in, so equal codes on two requests hash differently."""
    return hashlib.sha256(f'{request_public_id}:{code}'.encode()).hexdigest()


def code_matches(code: str, request_public_id: UUID, stored_hash: str) -> bool:
    """Whether ``code`` is the one whose hash was stored, compared in constant time."""
    return hmac.compare_digest(hash_code(code, request_public_id), stored_hash)
