"""Write the API's OpenAPI document to ``openapi.json``.

The client generates its TypeScript types from that file, and Prism, the mock API server the
client can run against, serves its examples. The document also lists the values of each
status the client shows a label for, even before any route returns that status.

Run with ``just openapi``. ``tests/test_openapi.py`` fails while the committed document
differs from the code.
"""

import copy
import json
from pathlib import Path
from typing import Any

from pydantic import TypeAdapter

from licensing_api.__main__ import app
from licensing_api.repo.participation_application import ApplicationStatus
from licensing_api.repo.privilege_request import PrivilegeRequestStatus
from licensing_api.repo.status import (
    LicenseComputedStatus,
    PrivilegeComputedStatus,
    PublicPrivilegeStatus,
)

OPENAPI_DOCUMENT_PATH = Path(__file__).parents[1] / 'openapi.json'
# The status enums the client shows labels for. Each is added to the document even when no
# route returns it yet. When a route does return one, FastAPI writes the same schema under
# the same name, so the document never holds it twice.
STATUS_ENUMS = (
    ApplicationStatus,
    PrivilegeRequestStatus,
    PrivilegeComputedStatus,
    LicenseComputedStatus,
    PublicPrivilegeStatus,
)


def build_openapi_document() -> dict[str, Any]:
    """Return the app's OpenAPI document, with the status enums added and ``null`` example values restored.

    FastAPI leaves a field out of a schema's example when its value is ``null``. Each is put
    back so that Prism's mock responses include every field.
    """
    openapi = copy.deepcopy(app.openapi())
    for enum in STATUS_ENUMS:
        openapi['components']['schemas'].setdefault(enum.__name__, TypeAdapter(enum).json_schema())
    for schema in openapi['components']['schemas'].values():
        for example in schema.get('examples', []):
            for name in schema.get('required', []):
                example.setdefault(name, None)
    return openapi


def main() -> None:
    """Write the document to ``openapi.json`` with sorted keys, so that writing it again changes only what the code changed."""
    OPENAPI_DOCUMENT_PATH.write_text(
        json.dumps(build_openapi_document(), indent=2, sort_keys=True) + '\n'
    )


if __name__ == '__main__':
    main()
