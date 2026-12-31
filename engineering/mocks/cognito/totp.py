#!/usr/bin/env python3
"""Compute the code an authenticator app shows for a local user, as Cognito checks it.

The startup script (create_local_pool.py) enrols each local user in an authenticator and saves
the user's secret key in AUTHENTICATOR_KEYS_FILE. This script is the one place codes are computed:
the startup script uses it to finish enrolment, `just totp <email>` prints a code for a developer,
and the end-to-end tests use it to answer the sign-in page.

Usage:
    totp.py <email>    print that user's current code
    totp.py --key KEY  print the current code for a secret key, such as one the sign-in page shows
    totp.py --ready    exit 0 once the startup script has finished (the container's health check)
"""

import base64
import hashlib
import hmac
import json
import struct
import sys
import time
import urllib.request
from pathlib import Path

# Kept in the container's data volume, so it is deleted with the users it belongs to.
AUTHENTICATOR_KEYS_FILE = Path('/data/local-cognito/authenticator-keys.json')

# Where the Cognito mock says whether its startup scripts have finished.
_STARTUP_STATUS_URL = 'http://localhost:4566/_floci/init'
_CODE_PERIOD_SECONDS = 30
_CODE_DIGITS = 6


def get_authenticator_code_for_key(secret_key: str, at_unix_time: float | None = None) -> str:
    """Return the six-digit code for a base32 secret key at a time, by default now (RFC 6238)."""
    padded_key = secret_key.upper() + '=' * (-len(secret_key) % 8)
    # The code changes every 30 seconds: it is computed from the number of 30-second periods
    # since 1970, written as eight bytes and signed with the key.
    period_number = int(
        (time.time() if at_unix_time is None else at_unix_time) // _CODE_PERIOD_SECONDS
    )
    signature = hmac.new(
        base64.b32decode(padded_key), struct.pack('>Q', period_number), hashlib.sha1
    ).digest()
    # The last four bits of the signature say where in it to read four bytes as a number, whose
    # top bit is dropped so that it is never negative.
    offset = signature[-1] & 0x0F
    number = struct.unpack('>I', signature[offset : offset + 4])[0] & 0x7FFFFFFF
    # The code is that number's last six digits, with leading zeros kept.
    return str(number % 10**_CODE_DIGITS).zfill(_CODE_DIGITS)


def _has_startup_script_finished() -> bool:
    """Return whether every local user is enrolled and the Cognito mock's startup scripts have finished."""
    if not AUTHENTICATOR_KEYS_FILE.exists():
        return False
    with urllib.request.urlopen(_STARTUP_STATUS_URL, timeout=2) as response:
        return json.load(response)['completed']['ready']


def main(arguments: list[str]) -> int:
    """Run the command line described at the top of this file, and return its exit status."""
    if arguments == ['--ready']:
        return 0 if _has_startup_script_finished() else 1
    if len(arguments) == 2 and arguments[0] == '--key':
        print(get_authenticator_code_for_key(arguments[1]))
        return 0
    if len(arguments) != 1 or arguments[0].startswith('-'):
        print(__doc__, file=sys.stderr)
        return 2
    email = arguments[0]
    secret_keys_by_email = (
        json.loads(AUTHENTICATOR_KEYS_FILE.read_text()) if AUTHENTICATOR_KEYS_FILE.exists() else {}
    )
    if email not in secret_keys_by_email:
        print(
            f'No authenticator for {email}. Run `just infra` to recreate the local users.',
            file=sys.stderr,
        )
        return 1
    print(get_authenticator_code_for_key(secret_keys_by_email[email]))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
