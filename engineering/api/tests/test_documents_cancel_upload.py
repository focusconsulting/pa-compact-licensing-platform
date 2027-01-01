"""Cancelling an upload: who may cancel, which documents can be cancelled, and what is recorded."""

import uuid

from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.repo.document import Document, ScanStatus
from licensing_api.repo.domain_event import DomainEvent, EventType
from licensing_api.repo.history import DocumentHistory
from licensing_api.repo.user import User
from tests.conftest import AuthHeaderBuilder
from tests.factories import make_user
from tests.route_helpers import run_on_app_event_loop

_MY_DOCUMENTS_ENDPOINT = '/api/me/documents'
_UPLOAD_REQUEST_BODY = {
    'file_name': 'certificate.pdf',
    'content_type': 'application/pdf',
    'size_bytes': 1000,
    'kind': 'nccpa_certificate',
}


def _make_pa(client: TestClient, session: AsyncSession) -> User:
    """Insert a PA's user, with no practitioner record, and return it."""
    return run_on_app_event_loop(client, lambda: make_user(session, role='licensee'))


def _request_upload_and_return_document(
    client: TestClient, pa_auth_header: AuthHeaderBuilder, pa: User
) -> dict[str, object]:
    """Ask for an upload link as ``pa`` and return the new ``pending`` document as the API describes it. No file is sent to storage."""
    response = client.post(
        _MY_DOCUMENTS_ENDPOINT, json=_UPLOAD_REQUEST_BODY, headers=pa_auth_header(pa.email)
    )
    return response.json()['data']['document']


def _build_cancel_upload_url(document_id: object) -> str:
    """Return the path that cancels the upload of the document with this ID."""
    return f'{_MY_DOCUMENTS_ENDPOINT}/{document_id}/cancel-upload'


def _fetch_document(client: TestClient, session: AsyncSession, document_id: object) -> Document:
    """Return the stored document with this public ID."""

    async def _select_document() -> Document:
        statement = select(Document).where(col(Document.public_id) == uuid.UUID(str(document_id)))
        return (await session.scalars(statement)).one()

    return run_on_app_event_loop(client, _select_document)


def _record_scan_status(
    client: TestClient, session: AsyncSession, document_id: object, scan_status: ScanStatus
) -> None:
    """Save ``scan_status`` on the document, as the Worker does when the malware scan finishes."""
    document = _fetch_document(client, session, document_id)
    document.scan_status = scan_status
    run_on_app_event_loop(client, session.flush)


def test_cancelling_a_pending_upload_returns_200_and_the_document_with_scan_status_error(
    client, pa_auth_header, route_db_session
):
    pa = _make_pa(client, route_db_session)
    document = _request_upload_and_return_document(client, pa_auth_header, pa)

    response = client.post(
        _build_cancel_upload_url(document['id']), headers=pa_auth_header(pa.email)
    )

    assert response.status_code == 200
    assert response.json() == {'data': {**document, 'scan_status': 'error'}}


def test_cancelling_a_pending_upload_saves_the_time_it_was_cancelled_and_no_file_version(
    client, pa_auth_header, route_db_session
):
    pa = _make_pa(client, route_db_session)
    document_id = _request_upload_and_return_document(client, pa_auth_header, pa)['id']

    client.post(_build_cancel_upload_url(document_id), headers=pa_auth_header(pa.email))

    document = _fetch_document(client, route_db_session, document_id)
    assert document.scanned_at is not None
    assert (
        document.scan_status,
        document.scan_checked_at,
        document.scanned_version_id,
        document.owner_type,
    ) == (ScanStatus.ERROR, document.scanned_at, None, None)


def test_cancelling_a_pending_upload_writes_one_history_row_by_the_pa(
    client, pa_auth_header, route_db_session
):
    pa = _make_pa(client, route_db_session)
    document_id = _request_upload_and_return_document(client, pa_auth_header, pa)['id']

    client.post(_build_cancel_upload_url(document_id), headers=pa_auth_header(pa.email))

    document = _fetch_document(client, route_db_session, document_id)

    async def _fetch_history_rows_after_the_first() -> list[DocumentHistory]:
        statement = (
            select(DocumentHistory)
            .where(col(DocumentHistory.entity_id) == document.id)
            .order_by(col(DocumentHistory.id))
        )
        # The first row is the upload request's.
        return list((await route_db_session.scalars(statement)).all())[1:]

    [history_row] = run_on_app_event_loop(client, _fetch_history_rows_after_the_first)
    assert history_row.updated is not None
    # The row holds the new value of each column the cancellation changed.
    assert (history_row.changed_by, sorted(history_row.updated)) == (
        pa.id,
        ['scan_checked_at', 'scan_status', 'scanned_at'],
    )
    assert history_row.updated['scan_status'] == 'error'


def test_cancelling_a_pending_upload_emits_one_document_upload_cancelled_event(
    client, pa_auth_header, route_db_session
):
    pa = _make_pa(client, route_db_session)
    document_id = _request_upload_and_return_document(client, pa_auth_header, pa)['id']

    client.post(_build_cancel_upload_url(document_id), headers=pa_auth_header(pa.email))

    document = _fetch_document(client, route_db_session, document_id)

    async def _fetch_document_events() -> list[DomainEvent]:
        statement = (
            select(DomainEvent)
            .where(
                col(DomainEvent.aggregate_type) == 'documents',
                col(DomainEvent.aggregate_id) == document.id,
            )
            .order_by(col(DomainEvent.id))
        )
        return list((await route_db_session.scalars(statement)).all())

    events = run_on_app_event_loop(client, _fetch_document_events)
    assert [(event.type, event.payload, event.actor_user_id) for event in events] == [
        (EventType.DOCUMENT_UPLOADED, {}, pa.id),
        (EventType.DOCUMENT_UPLOAD_CANCELLED, {}, pa.id),
    ]


def test_cancelling_an_upload_whose_scan_found_it_clean_returns_409_and_leaves_it_clean(
    client, pa_auth_header, route_db_session
):
    pa = _make_pa(client, route_db_session)
    document_id = _request_upload_and_return_document(client, pa_auth_header, pa)['id']
    _record_scan_status(client, route_db_session, document_id, ScanStatus.CLEAN)

    response = client.post(_build_cancel_upload_url(document_id), headers=pa_auth_header(pa.email))

    assert response.status_code == 409
    assert response.json() == {
        'code': 'INVALID_TRANSITION',
        'details': ['The upload cannot be cancelled: its malware scan is clean'],
    }
    assert _fetch_document(client, route_db_session, document_id).scan_status == ScanStatus.CLEAN


def test_cancelling_an_upload_a_second_time_returns_409(client, pa_auth_header, route_db_session):
    pa = _make_pa(client, route_db_session)
    document_id = _request_upload_and_return_document(client, pa_auth_header, pa)['id']
    client.post(_build_cancel_upload_url(document_id), headers=pa_auth_header(pa.email))

    response = client.post(_build_cancel_upload_url(document_id), headers=pa_auth_header(pa.email))

    assert response.status_code == 409
    assert response.json() == {
        'code': 'INVALID_TRANSITION',
        'details': ['The upload cannot be cancelled: its malware scan is error'],
    }


def test_cancelling_another_pas_upload_returns_404_and_leaves_it_pending(
    client, pa_auth_header, route_db_session
):
    uploader = _make_pa(client, route_db_session)
    another_pa = _make_pa(client, route_db_session)
    document_id = _request_upload_and_return_document(client, pa_auth_header, uploader)['id']

    response = client.post(
        _build_cancel_upload_url(document_id), headers=pa_auth_header(another_pa.email)
    )

    assert response.status_code == 404
    assert response.json() == {'code': 'NOT_FOUND', 'details': ['No such document']}
    assert _fetch_document(client, route_db_session, document_id).scan_status == ScanStatus.PENDING


def test_cancelling_an_upload_with_an_unknown_document_id_returns_404(
    client, pa_auth_header, route_db_session
):
    pa = _make_pa(client, route_db_session)

    response = client.post(_build_cancel_upload_url(uuid.uuid4()), headers=pa_auth_header(pa.email))

    assert response.status_code == 404
    assert response.json() == {'code': 'NOT_FOUND', 'details': ['No such document']}
