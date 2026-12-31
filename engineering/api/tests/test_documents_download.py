"""Who may see and download a document, and what a download records (Rule 4 §4.5)."""

import uuid
from dataclasses import dataclass
from datetime import date

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.config import UserPool
from licensing_api.repo.audit_log import AuditLogEntry
from licensing_api.repo.document import Document, DocumentOwnerType, ScanStatus, build_storage_key
from licensing_api.repo.participation_application import ParticipationApplication
from licensing_api.repo.practitioner import Practitioner
from licensing_api.repo.privilege_request import PrivilegeRequest
from licensing_api.repo.sii_report import SiiReport
from licensing_api.repo.user import User
from licensing_api.storage import Storage
from tests.conftest import TEST_SETTINGS, AuthHeaderBuilder
from tests.factories import (
    get_system_user_id,
    make_adverse_action,
    make_issued_privilege,
    make_practitioner,
    make_user,
)
from tests.route_helpers import run_on_app_event_loop

_DOCUMENTS_BUCKET = TEST_SETTINGS.s3_documents_bucket

# Which callers may see each document, by the names _make_visibility_scenario gives them. The
# PA's state of qualifying license is KS and they hold a privilege in OK; OK reported the adverse
# action and CO the report of significant investigative information. MO holds nothing.
_CALLERS_WHO_SEE_EACH_DOCUMENT = {
    'practitioner': {'pa', 'ks_state_staff', 'ok_state_staff', 'compact_admin'},
    'application': {'pa', 'ks_state_staff', 'compact_admin'},
    'privilege_request': {'pa', 'ok_state_staff', 'compact_admin'},
    'adverse_action': {'ks_state_staff', 'ok_state_staff', 'compact_admin'},
    'sii_report': {'ks_state_staff', 'ok_state_staff', 'co_state_staff', 'compact_admin'},
    'state_of_ks': {'ks_state_staff', 'compact_admin'},
    'unattached_uploaded_by_ks_state_staff': {'ks_state_staff', 'compact_admin'},
    'unattached_uploaded_by_pa': {'pa', 'compact_admin'},
}
_STAFF_STATE_CODES = ('KS', 'OK', 'CO', 'MO')


@dataclass
class Caller:
    """A user, the documents endpoint their role calls, and the Cognito pool they sign in to."""

    email: str
    documents_endpoint: str
    pool: UserPool = UserPool.STAFF


@dataclass
class VisibilityScenario:
    """One PA's records with a document on each, and the users who try to read them.

    ``documents`` is keyed by the record each document belongs to, and ``callers`` by who the
    user is.
    """

    callers: dict[str, Caller]
    documents: dict[str, Document]


async def _make_document(
    session: AsyncSession,
    created_by: int,
    *,
    owner_type: DocumentOwnerType | None = None,
    owner_id: int | None = None,
    owner_key: str | None = None,
    uploaded_in_state: str | None = None,
    scan_status: ScanStatus = ScanStatus.CLEAN,
    scanned_version_id: str | None = 'v1',
) -> Document:
    """Insert a one-byte PDF's document row. By default it is attached to no record, and its scan found it clean."""
    public_id = uuid.uuid4()
    document = Document(
        public_id=public_id,
        owner_type=owner_type,
        owner_id=owner_id,
        owner_key=owner_key,
        uploaded_in_state=uploaded_in_state,
        kind='proof',
        file_name='order.pdf',
        content_type='application/pdf',
        size_bytes=1,
        storage_key=build_storage_key(public_id),
        scan_status=scan_status,
        scanned_version_id=scanned_version_id,
        created_by=created_by,
    )
    session.add(document)
    await session.flush()
    return document


async def _make_state_staff_with_permissions(
    session: AsyncSession, state_code: str, permissions: list[str]
) -> User:
    """Insert a staff member of the state who holds ``permissions`` in it, and return the user."""
    return await make_user(
        session,
        role='state_staff',
        state_code=state_code,
        permissions={state_code: permissions},
    )


async def _make_visibility_scenario(session: AsyncSession) -> VisibilityScenario:
    """Insert a PA with a document on each kind of record, and a user of each kind who might read them.

    The PA's state of qualifying license is KS and they hold a privilege in OK. OK reported an
    adverse action against them and CO a report of significant investigative information.
    """
    system_user_id = await get_system_user_id(session)
    privilege = await make_issued_privilege(session)
    practitioner = await session.get(Practitioner, privilege.practitioner_id)
    request = await session.get(PrivilegeRequest, privilege.privilege_request_id)
    assert practitioner is not None and request is not None
    application = await session.get(ParticipationApplication, request.participation_application_id)
    pa = await session.get(User, practitioner.user_id)
    assert application is not None and pa is not None
    adverse_action = await make_adverse_action(session, privilege)
    sii_report = SiiReport(
        practitioner_id=practitioner.id,  # type: ignore[arg-type]  # a loaded row has an id
        reporting_state_code='CO',
        description='Investigation opened.',
        contact_name='CO Board',
        contact_email='board@co.example.gov',
        determined_on=date(2026, 7, 1),
        created_by=system_user_id,
    )
    session.add(sii_report)
    await session.flush()
    state_staff_by_state_code = {
        code: await _make_state_staff_with_permissions(session, code, ['read_private', 'write'])
        for code in _STAFF_STATE_CODES
    }
    compact_admin = await make_user(session, role='compact_admin')
    another_pa = await session.get(User, (await make_practitioner(session)).user_id)
    assert another_pa is not None

    documents = {
        'practitioner': await _make_document(
            session,
            system_user_id,
            owner_type=DocumentOwnerType.PRACTITIONER,
            owner_id=practitioner.id,
        ),
        'application': await _make_document(
            session,
            system_user_id,
            owner_type=DocumentOwnerType.PARTICIPATION_APPLICATION,
            owner_id=application.id,
        ),
        'privilege_request': await _make_document(
            session,
            system_user_id,
            owner_type=DocumentOwnerType.PRIVILEGE_REQUEST,
            owner_id=request.id,
        ),
        'adverse_action': await _make_document(
            session,
            system_user_id,
            owner_type=DocumentOwnerType.ADVERSE_ACTION,
            owner_id=adverse_action.id,
        ),
        'sii_report': await _make_document(
            session, system_user_id, owner_type=DocumentOwnerType.SII_REPORT, owner_id=sii_report.id
        ),
        'state_of_ks': await _make_document(
            session, system_user_id, owner_type=DocumentOwnerType.STATE, owner_key='KS'
        ),
        'unattached_uploaded_by_ks_state_staff': await _make_document(
            session,
            state_staff_by_state_code['KS'].id,  # type: ignore[arg-type]  # flushed rows have ids
            uploaded_in_state='KS',
        ),
        'unattached_uploaded_by_pa': await _make_document(session, pa.id),  # type: ignore[arg-type]  # flushed rows have ids
    }
    callers = {
        'pa': Caller(pa.email, '/api/me/documents', UserPool.PA),
        'another_pa': Caller(another_pa.email, '/api/me/documents', UserPool.PA),
        'compact_admin': Caller(compact_admin.email, '/api/commission/documents'),
        **{
            f'{code.lower()}_state_staff': Caller(user.email, f'/api/states/{code}/documents')
            for code, user in state_staff_by_state_code.items()
        },
    }
    return VisibilityScenario(callers=callers, documents=documents)


def test_a_documents_details_return_200_to_the_callers_who_may_see_it_and_404_to_the_rest(
    client, auth_header, route_db_session
):
    scenario = run_on_app_event_loop(client, lambda: _make_visibility_scenario(route_db_session))

    status_codes = {
        document_name: {
            caller_name: client.get(
                f'{caller.documents_endpoint}/{document.public_id}',
                headers=auth_header(caller.email, caller.pool),
            ).status_code
            for caller_name, caller in scenario.callers.items()
        }
        for document_name, document in scenario.documents.items()
    }

    assert status_codes == {
        document_name: {
            caller_name: 200 if caller_name in callers_who_see_it else 404
            for caller_name in scenario.callers
        }
        for document_name, callers_who_see_it in _CALLERS_WHO_SEE_EACH_DOCUMENT.items()
    }


def test_state_staff_downloading_a_document_their_state_may_not_see_returns_404(
    client, auth_header, route_db_session
):
    # An application's documents are seen by the PA's state of qualifying license, here KS. MO
    # has no part in this PA's records, so its staff get the same 404 as for an unknown document.
    scenario = run_on_app_event_loop(client, lambda: _make_visibility_scenario(route_db_session))
    application_document = scenario.documents['application']
    ks_state_staff = scenario.callers['ks_state_staff']
    mo_state_staff = scenario.callers['mo_state_staff']

    allowed = client.get(
        f'{ks_state_staff.documents_endpoint}/{application_document.public_id}/download',
        headers=auth_header(ks_state_staff.email),
    )
    refused = client.get(
        f'{mo_state_staff.documents_endpoint}/{application_document.public_id}/download',
        headers=auth_header(mo_state_staff.email),
    )

    assert allowed.status_code == 200
    assert refused.status_code == 404
    assert refused.json() == {'code': 'NOT_FOUND', 'details': ['No such document']}


def test_state_staff_without_the_read_private_permission_reading_a_document_returns_403(
    client, auth_header, route_db_session
):
    async def _make_two_ks_staff_and_a_ks_document() -> tuple[User, User, Document]:
        with_read_private = await _make_state_staff_with_permissions(
            route_db_session, 'KS', ['read_private']
        )
        without_read_private = await _make_state_staff_with_permissions(
            route_db_session, 'KS', ['write']
        )
        document = await _make_document(
            route_db_session,
            without_read_private.id,  # type: ignore[arg-type]  # flushed rows have ids
            uploaded_in_state='KS',
        )
        return with_read_private, without_read_private, document

    with_read_private, without_read_private, document = run_on_app_event_loop(
        client, _make_two_ks_staff_and_a_ks_document
    )
    document_url = f'/api/states/KS/documents/{document.public_id}'

    allowed = client.get(document_url, headers=auth_header(with_read_private.email))
    refused = client.get(document_url, headers=auth_header(without_read_private.email))

    assert allowed.status_code == 200
    assert refused.status_code == 403
    assert refused.json() == {
        'code': 'FORBIDDEN',
        'details': ['You need the read_private permission'],
    }


async def _make_scanned_document_with_a_later_unscanned_version(
    session: AsyncSession, storage: Storage, created_by: int, uploaded_in_state: str | None = None
) -> Document:
    """Insert a clean document and store two versions of its file: the one that was scanned, then a later one.

    This is what the bucket holds when an upload link is used a second time after the scan.
    """
    document = await _make_document(
        session, created_by, uploaded_in_state=uploaded_in_state, scanned_version_id=None
    )
    scanned_version_id = storage._client.put_object(
        Bucket=_DOCUMENTS_BUCKET, Key=document.storage_key, Body=b'%PDF-1.7 scanned'
    )['VersionId']
    storage._client.put_object(
        Bucket=_DOCUMENTS_BUCKET, Key=document.storage_key, Body=b'%PDF-1.7 later'
    )
    document.scanned_version_id = scanned_version_id
    await session.flush()
    return document


def _fetch_document_audit_entries(
    client: TestClient, session: AsyncSession, document: Document
) -> list[AuditLogEntry]:
    """Return the audit entries written about the document."""

    async def _select_audit_entries() -> list[AuditLogEntry]:
        statement = select(AuditLogEntry).where(
            col(AuditLogEntry.entity_type) == 'documents',
            col(AuditLogEntry.entity_id) == document.id,
        )
        return list((await session.scalars(statement)).all())

    return run_on_app_event_loop(client, _select_audit_entries)


def test_a_download_link_serves_the_version_that_was_scanned_not_a_later_one(
    client, pa_auth_header, route_db_session, storage
):
    pa = run_on_app_event_loop(client, lambda: make_user(route_db_session, role='licensee'))
    document = run_on_app_event_loop(
        client,
        lambda: _make_scanned_document_with_a_later_unscanned_version(
            route_db_session, storage, pa.id
        ),
    )

    response = client.get(
        f'/api/me/documents/{document.public_id}/download', headers=pa_auth_header(pa.email)
    )

    assert response.status_code == 200
    assert httpx.get(response.json()['data']['url']).content == b'%PDF-1.7 scanned'


def test_a_download_by_a_pa_writes_no_audit_entry(
    client, pa_auth_header, route_db_session, storage
):
    pa = run_on_app_event_loop(client, lambda: make_user(route_db_session, role='licensee'))
    document = run_on_app_event_loop(
        client,
        lambda: _make_scanned_document_with_a_later_unscanned_version(
            route_db_session, storage, pa.id
        ),
    )

    response = client.get(
        f'/api/me/documents/{document.public_id}/download', headers=pa_auth_header(pa.email)
    )

    assert response.status_code == 200
    assert _fetch_document_audit_entries(client, route_db_session, document) == []


def test_a_download_by_state_staff_or_a_compact_admin_writes_an_audit_entry(
    client, auth_header, route_db_session, storage
):
    ks_state_staff = run_on_app_event_loop(
        client,
        lambda: _make_state_staff_with_permissions(
            route_db_session, 'KS', ['read_private', 'write']
        ),
    )
    compact_admin = run_on_app_event_loop(
        client, lambda: make_user(route_db_session, role='compact_admin')
    )
    document = run_on_app_event_loop(
        client,
        lambda: _make_scanned_document_with_a_later_unscanned_version(
            route_db_session, storage, ks_state_staff.id, 'KS'
        ),
    )

    for url, user in [
        (f'/api/states/KS/documents/{document.public_id}/download', ks_state_staff),
        (f'/api/commission/documents/{document.public_id}/download', compact_admin),
    ]:
        response = client.get(url, headers=auth_header(user.email))
        assert response.status_code == 200
        assert httpx.get(response.json()['data']['url']).content == b'%PDF-1.7 scanned'

    audit_entries = _fetch_document_audit_entries(client, route_db_session, document)
    assert [(entry.action, entry.actor_user_id) for entry in audit_entries] == [
        ('document.downloaded', ks_state_staff.id),
        ('document.downloaded', compact_admin.id),
    ]


def _make_document_and_download_it_as_its_uploader(
    client: TestClient,
    pa_auth_header: AuthHeaderBuilder,
    session: AsyncSession,
    scan_status: ScanStatus,
    scanned_version_id: str | None,
) -> httpx.Response:
    """Insert a PA and a document they uploaded, with the scan result given, and return the response to the PA's download request."""

    async def _make_pa_and_document() -> tuple[User, Document]:
        pa = await make_user(session, role='licensee')
        document = await _make_document(
            session,
            pa.id,  # type: ignore[arg-type]  # flushed rows have ids
            scan_status=scan_status,
            scanned_version_id=scanned_version_id,
        )
        return pa, document

    pa, document = run_on_app_event_loop(client, _make_pa_and_document)
    return client.get(
        f'/api/me/documents/{document.public_id}/download', headers=pa_auth_header(pa.email)
    )


@pytest.mark.parametrize(
    ('scan_status', 'scanned_version_id'),
    [(ScanStatus.PENDING, None), (ScanStatus.INFECTED, 'v1'), (ScanStatus.ERROR, None)],
    ids=['scan_not_finished', 'infected', 'scan_failed'],
)
def test_downloading_a_document_whose_scan_did_not_find_it_clean_returns_409(
    client, pa_auth_header, route_db_session, scan_status, scanned_version_id
):
    response = _make_document_and_download_it_as_its_uploader(
        client, pa_auth_header, route_db_session, scan_status, scanned_version_id
    )

    assert response.status_code == 409
    assert response.json() == {
        'code': 'DOCUMENT_NOT_CLEAN',
        'details': [f'The document cannot be downloaded: its malware scan is {scan_status}'],
    }


def test_downloading_a_clean_document_with_no_record_of_which_version_was_scanned_returns_409(
    client, pa_auth_header, route_db_session
):
    # A download link serves only the version of the file that was scanned. With no record of
    # which version that was, the link could serve a version nobody scanned, so there is no link.
    response = _make_document_and_download_it_as_its_uploader(
        client, pa_auth_header, route_db_session, ScanStatus.CLEAN, scanned_version_id=None
    )

    assert response.status_code == 409
    assert response.json() == {
        'code': 'DOCUMENT_NOT_CLEAN',
        'details': [
            'The document cannot be downloaded: no record says which version of the file was scanned'
        ],
    }


def test_a_clean_document_with_its_scanned_version_recorded_returns_a_download_link(
    client, pa_auth_header, route_db_session
):
    response = _make_document_and_download_it_as_its_uploader(
        client, pa_auth_header, route_db_session, ScanStatus.CLEAN, scanned_version_id='v1'
    )

    assert response.status_code == 200
    # The link and its expiry time differ on every call, so only their presence is checked.
    assert set(response.json()['data']) == {'url', 'expires_at'}


def test_an_unattached_document_uploaded_for_ok_is_seen_by_ok_staff_and_not_by_ks_staff(
    client, auth_header, route_db_session
):
    # The uploader works for KS and also holds grants in OK. The document belongs to OK, the
    # state in the upload's path, and not to KS, the uploader's own state.
    ks_staff_with_ok_grants = run_on_app_event_loop(
        client,
        lambda: make_user(
            route_db_session,
            role='state_staff',
            state_code='KS',
            permissions={'KS': ['read_private'], 'OK': ['read_private', 'write']},
        ),
    )
    ks_state_staff = run_on_app_event_loop(
        client,
        lambda: _make_state_staff_with_permissions(
            route_db_session, 'KS', ['read_private', 'write']
        ),
    )
    ok_state_staff = run_on_app_event_loop(
        client,
        lambda: _make_state_staff_with_permissions(
            route_db_session, 'OK', ['read_private', 'write']
        ),
    )
    uploaded_document = client.post(
        '/api/states/OK/documents',
        json={
            'file_name': 'order.pdf',
            'content_type': 'application/pdf',
            'size_bytes': 10,
            'kind': 'order',
        },
        headers=auth_header(ks_staff_with_ok_grants.email),
    ).json()['data']['document']

    seen_by_ok = client.get(
        f'/api/states/OK/documents/{uploaded_document["id"]}',
        headers=auth_header(ok_state_staff.email),
    )
    seen_by_ks = client.get(
        f'/api/states/KS/documents/{uploaded_document["id"]}',
        headers=auth_header(ks_state_staff.email),
    )

    assert seen_by_ok.status_code == 200
    assert seen_by_ok.json() == {'data': uploaded_document}
    assert seen_by_ks.status_code == 404
    assert seen_by_ks.json() == {'code': 'NOT_FOUND', 'details': ['No such document']}
