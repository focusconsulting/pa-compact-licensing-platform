#!/usr/bin/env python3
"""Exit 0 once the startup script (create_local_pool.py) has created every local user, and 1 until then.

The container's health check, in the Dockerfile, runs this script.
"""

import json
import sys
import urllib.request

from totp import AUTHENTICATOR_KEYS_FILE

# Floci answers here with whether the scripts it runs at startup have finished.
_FLOCI_STARTUP_SCRIPTS_STATUS_URL = 'http://localhost:4566/_floci/init'


def _startup_script_finished() -> bool:
    """Return whether the startup script has saved the authenticator keys and Floci says it has ended."""
    if not AUTHENTICATOR_KEYS_FILE.exists():
        return False
    with urllib.request.urlopen(_FLOCI_STARTUP_SCRIPTS_STATUS_URL, timeout=2) as response:
        return json.load(response)['completed']['ready']


if __name__ == '__main__':
    sys.exit(0 if _startup_script_finished() else 1)
