"""Test data and helpers shared by the tests of the two things a state's staff read about a PA: an application's case, and the PA's record in their state."""

from datetime import date
from typing import Any
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.repo.document import Document, build_storage_key
from licensing_api.repo.practitioner import Practitioner
from licensing_api.repo.user import User
from tests.factories import make_qualifying_license
from tests.route_helpers import format_time_as_json, run_on_app_event_loop

# The columns of a PA who has filled in every part of their profile.
PA_PROFILE_FIELDS: dict[str, Any] = {
    'legal_first_name': 'Jordan',
    'legal_middle_name': 'Alex',
    'legal_last_name': 'Sample',
    'date_of_birth': date(1988, 3, 14),
    'correspondence_email': 'jordan@sample-pa.example',
    'residence_line1': '100 Sample Street',
    'residence_city': 'Sample City',
    'residence_region': 'KS',
    'residence_postal_code': '66002',
    'nccpa_certification_number': '1234567',
    'pa_program_name': 'Sample University PA program',
    'pa_program_graduation_year': 2015,
}
# The ``personal`` block the API returns for a PA inserted with ``PA_PROFILE_FIELDS``, before any
# state has verified a field.
EXPECTED_PERSONAL_INFORMATION: dict[str, Any] = {
    'legal_name': 'Jordan Alex Sample',
    'date_of_birth': '1988-03-14',
    'correspondence_email': 'jordan@sample-pa.example',
    'phone': None,
    'residence_line1': '100 Sample Street',
    'residence_line2': None,
    'residence_city': 'Sample City',
    'residence_region': 'KS',
    'residence_postal_code': '66002',
    'other_names': [],
    'npi': None,
    'nccpa_certification_number': '1234567',
    'nccpa_certification_status': None,
    'nccpa_certification_expires_on': None,
    'pa_program_name': 'Sample University PA program',
    'pa_program_graduation_year': 2015,
    'verified': {},
}
# The PDF ``insert_unattached_state_document`` inserts, as the API returns its file fields.
_STATE_DOCUMENT_FILE: dict[str, Any] = {
    'file_name': 'license-check.pdf',
    'content_type': 'application/pdf',
    'size_bytes': 1,
    'kind': 'proof',
}


def make_kansas_license_on_record(
    client: TestClient,
    session: AsyncSession,
    practitioner: Practitioner,
    license_number: str,
    expires_on: date,
    **license_fields: Any,
) -> dict[str, Any]:
    """Insert Kansas's record of license ``license_number``, linked to ``practitioner``, and return it as the case shows it.

    ``license_fields`` replace the record's other columns: ``practitioner_id=None`` links it to no PA.
    """

    async def _insert_license() -> dict[str, Any]:
        license = await make_qualifying_license(
            session,
            practitioner,
            state_code='KS',
            license_number=license_number,
            issued_on=date(2021, 7, 1),
            expires_on=expires_on,
            **license_fields,
        )
        return {
            'license_number': license_number,
            'expires_on': expires_on.isoformat(),
            'issued_on': '2021-07-01',
            'status': 'active',
            'is_unrestricted': True,
            'source': 'manual',
            'as_of': format_time_as_json(license.updated_at or license.created_at),
        }

    return run_on_app_event_loop(client, _insert_license)


def insert_unattached_state_document(
    client: TestClient,
    session: AsyncSession,
    uploader_email: str,
    state_code: str = 'KS',
    scan_status: str = 'clean',
) -> Document:
    """Insert the PDF ``_STATE_DOCUMENT_FILE`` as uploaded by ``uploader_email`` for ``state_code`` and attached to nothing, and return it.

    ``scan_status`` is the result of its malware scan.
    """

    async def _insert_document() -> Document:
        uploader_id = (
            await session.scalars(select(User.id).where(col(User.email) == uploader_email))
        ).one()
        document = Document(
            **_STATE_DOCUMENT_FILE,
            scan_status=scan_status,
            uploaded_in_state=state_code,
            storage_key=build_storage_key(uuid4()),
            scanned_version_id='v1',
            created_by=uploader_id,
        )
        session.add(document)
        await session.flush()
        return document

    return run_on_app_event_loop(client, _insert_document)


def build_expected_state_document(document: Document) -> dict[str, Any]:
    """Build a document from ``insert_unattached_state_document`` as the API returns it."""
    return {
        'id': str(document.public_id),
        **_STATE_DOCUMENT_FILE,
        'scan_status': document.scan_status,
        'created_at': format_time_as_json(document.created_at),
    }
