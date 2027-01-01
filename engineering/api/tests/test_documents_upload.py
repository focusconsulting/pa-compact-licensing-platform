"""Uploading a document: the API's limits, the link it returns, and what it records."""

import uuid
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.context import ChangeContext
from licensing_api.documents import MAX_DOCUMENT_BYTES
from licensing_api.repo.document import Document, DocumentOwnerType, ScanStatus
from licensing_api.repo.document_owner import attach_document_to_owner
from licensing_api.repo.domain_event import DomainEvent, EventType
from licensing_api.repo.history import DocumentHistory
from licensing_api.repo.user import User
from tests.conftest import AuthHeaderBuilder
from tests.factories import make_practitioner, make_user
from tests.route_helpers import run_on_app_event_loop

_MY_DOCUMENTS_ENDPOINT = '/api/me/documents'


def _build_upload_request_body(**overrides: object) -> dict[str, object]:
    """Return a valid request to upload a 1,000-byte PDF, with ``overrides`` replacing or adding fields."""
    return {
        'file_name': 'certificate.pdf',
        'content_type': 'application/pdf',
        'size_bytes': 1000,
        'kind': 'nccpa_certificate',
        **overrides,
    }


def _make_pa(client: TestClient, session: AsyncSession) -> User:
    """Insert a PA's user, with no practitioner record, and return it."""
    return run_on_app_event_loop(client, lambda: make_user(session, role='licensee'))


def _make_ks_state_staff_with_permissions(
    client: TestClient, session: AsyncSession, ks_permissions: list[str]
) -> User:
    """Insert a Kansas staff member who holds ``ks_permissions`` in Kansas, and return the user."""
    return run_on_app_event_loop(
        client,
        lambda: make_user(
            session, role='state_staff', state_code='KS', permissions={'KS': ks_permissions}
        ),
    )


def _post_file_to_storage(
    upload_form: dict[str, Any], file_contents: bytes, content_type: str
) -> httpx.Response:
    """POST a file to the bucket with the upload form the API returned, as a browser would."""
    return httpx.post(
        upload_form['url'],
        data=upload_form['fields'],
        files={'file': ('f', file_contents, content_type)},
    )


def _request_upload_as_a_pa(
    client: TestClient,
    pa_auth_header: AuthHeaderBuilder,
    session: AsyncSession,
    **overrides: object,
) -> httpx.Response:
    """POST an upload request as a new PA. The request is valid apart from ``overrides``."""
    pa = _make_pa(client, session)
    return client.post(
        _MY_DOCUMENTS_ENDPOINT,
        json=_build_upload_request_body(**overrides),
        headers=pa_auth_header(pa.email),
    )


async def _fetch_document(session: AsyncSession, document_id: str) -> Document:
    """Return the document's database row, found by the ID the route returned."""
    statement = select(Document).where(col(Document.public_id) == uuid.UUID(document_id))
    return (await session.scalars(statement)).one()


async def _fetch_document_history(
    session: AsyncSession, document: Document
) -> list[DocumentHistory]:
    """Return the history rows written about the document."""
    statement = select(DocumentHistory).where(col(DocumentHistory.entity_id) == document.id)
    return list((await session.scalars(statement)).all())


def test_a_pa_uploads_20_mib_straight_to_storage_succeeds(client, pa_auth_header, route_db_session):
    response = _request_upload_as_a_pa(
        client, pa_auth_header, route_db_session, size_bytes=MAX_DOCUMENT_BYTES
    )

    assert response.status_code == 201
    data = response.json()['data']
    document = data['document']
    document_id = document.pop('id')
    del document['created_at']  # the database's clock sets it
    assert document == {
        'file_name': 'certificate.pdf',
        'content_type': 'application/pdf',
        'size_bytes': MAX_DOCUMENT_BYTES,
        'kind': 'nccpa_certificate',
        'scan_status': 'pending',
    }
    assert data['upload']['fields']['key'] == f'documents/{document_id}'
    stored = _post_file_to_storage(
        data['upload'], b'%PDF-' + b'0' * (MAX_DOCUMENT_BYTES - 5), 'application/pdf'
    )
    assert stored.status_code == 204


def test_an_upload_request_saves_a_pending_document_with_no_owner(
    client, pa_auth_header, route_db_session
):
    response = _request_upload_as_a_pa(client, pa_auth_header, route_db_session)
    document_id = response.json()['data']['document']['id']

    document = run_on_app_event_loop(client, lambda: _fetch_document(route_db_session, document_id))

    # A document has no owner until it is attached to a record, such as an application.
    assert document.model_dump(
        include={'storage_key', 'scan_status', 'owner_type', 'owner_id', 'owner_key'}
    ) == {
        'storage_key': f'documents/{document_id}',
        'scan_status': ScanStatus.PENDING,
        'owner_type': None,
        'owner_id': None,
        'owner_key': None,
    }


def test_an_upload_request_writes_one_history_row_by_the_uploader(
    client, pa_auth_header, route_db_session
):
    pa = _make_pa(client, route_db_session)
    response = client.post(
        _MY_DOCUMENTS_ENDPOINT, json=_build_upload_request_body(), headers=pa_auth_header(pa.email)
    )
    document = run_on_app_event_loop(
        client, lambda: _fetch_document(route_db_session, response.json()['data']['document']['id'])
    )

    histories = run_on_app_event_loop(
        client, lambda: _fetch_document_history(route_db_session, document)
    )

    # ``previous`` is None because the document is new.
    assert [(history.changed_by, history.previous) for history in histories] == [(pa.id, None)]


def test_an_upload_request_emits_one_document_uploaded_event(
    client, pa_auth_header, route_db_session
):
    response = _request_upload_as_a_pa(client, pa_auth_header, route_db_session)
    document = run_on_app_event_loop(
        client, lambda: _fetch_document(route_db_session, response.json()['data']['document']['id'])
    )

    async def _fetch_document_events() -> list[DomainEvent]:
        statement = select(DomainEvent).where(
            col(DomainEvent.aggregate_type) == 'documents',
            col(DomainEvent.aggregate_id) == document.id,
        )
        return list((await route_db_session.scalars(statement)).all())

    events = run_on_app_event_loop(client, _fetch_document_events)

    assert [event.type for event in events] == [EventType.DOCUMENT_UPLOADED]


def test_an_upload_request_for_21_mb_returns_422(client, pa_auth_header, route_db_session):
    # The limit is 20 MiB, which is 20,971,520 bytes.
    response = _request_upload_as_a_pa(
        client, pa_auth_header, route_db_session, size_bytes=21_000_000
    )

    assert response.status_code == 422
    assert response.json() == {
        'code': 'VALIDATION_ERROR',
        'details': ['body.size_bytes: Input should be less than or equal to 20971520'],
    }


@pytest.mark.parametrize(
    ('file_name', 'content_type'),
    [
        ('scan.PNG', 'image/png'),
        ('photo.jpeg', 'image/jpeg'),
        ('photo.jpg', 'image/jpeg'),
        ('roster.csv', 'text/csv'),
        (
            'order.docx',
            'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        ),
    ],
)
def test_an_upload_request_for_each_allowed_file_type_returns_201(
    client, pa_auth_header, route_db_session, file_name, content_type
):
    response = _request_upload_as_a_pa(
        client, pa_auth_header, route_db_session, file_name=file_name, content_type=content_type
    )

    assert response.status_code == 201


def test_an_upload_request_for_a_content_type_that_is_not_allowed_returns_422(
    client, pa_auth_header, route_db_session
):
    response = _request_upload_as_a_pa(
        client, pa_auth_header, route_db_session, content_type='text/html', file_name='page.html'
    )

    assert response.status_code == 422
    assert response.json() == {
        'code': 'VALIDATION_ERROR',
        'details': [
            "body.content_type: Input should be 'application/pdf', 'image/png', 'image/jpeg', "
            "'text/csv' or 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'"
        ],
    }


def test_an_upload_request_whose_file_extension_does_not_match_its_content_type_returns_422(
    client, pa_auth_header, route_db_session
):
    response = _request_upload_as_a_pa(
        client,
        pa_auth_header,
        route_db_session,
        file_name='certificate.exe',
        content_type='application/pdf',
    )

    assert response.status_code == 422
    assert response.json() == {
        'code': 'VALIDATION_ERROR',
        'details': ['body: Value error, file_name must end in .pdf for application/pdf'],
    }


def test_an_upload_request_whose_file_name_holds_a_path_returns_422(
    client, pa_auth_header, route_db_session
):
    response = _request_upload_as_a_pa(
        client, pa_auth_header, route_db_session, file_name='../certificate.pdf'
    )

    assert response.status_code == 422
    assert response.json() == {
        'code': 'VALIDATION_ERROR',
        'details': ["body.file_name: String should match pattern '^[^/\\\\\\x00-\\x1f\\x7f]+$'"],
    }


def test_an_upload_request_for_an_empty_file_returns_422(client, pa_auth_header, route_db_session):
    response = _request_upload_as_a_pa(client, pa_auth_header, route_db_session, size_bytes=0)

    assert response.status_code == 422
    assert response.json() == {
        'code': 'VALIDATION_ERROR',
        'details': ['body.size_bytes: Input should be greater than or equal to 1'],
    }


def test_an_upload_request_whose_kind_is_not_lowercase_letters_digits_and_underscores_returns_422(
    client, pa_auth_header, route_db_session
):
    response = _request_upload_as_a_pa(client, pa_auth_header, route_db_session, kind='Not A Slug')

    assert response.status_code == 422
    assert response.json() == {
        'code': 'VALIDATION_ERROR',
        'details': ["body.kind: String should match pattern '^[a-z][a-z0-9_]{0,49}$'"],
    }


def test_an_upload_request_with_an_unknown_field_returns_422(
    client, pa_auth_header, route_db_session
):
    response = _request_upload_as_a_pa(client, pa_auth_header, route_db_session, owner_id=1)

    assert response.status_code == 422
    assert response.json() == {
        'code': 'VALIDATION_ERROR',
        'details': ['body.owner_id: Extra inputs are not permitted'],
    }


def test_state_staff_can_only_upload_with_state_write_perm(client, auth_header, route_db_session):
    ks_state_staff_with_write = _make_ks_state_staff_with_permissions(
        client, route_db_session, ['write']
    )
    ks_state_staff_without_write = _make_ks_state_staff_with_permissions(
        client, route_db_session, ['read_private']
    )

    allowed = client.post(
        '/api/states/KS/documents',
        json=_build_upload_request_body(),
        headers=auth_header(ks_state_staff_with_write.email),
    )
    refused = client.post(
        '/api/states/KS/documents',
        json=_build_upload_request_body(),
        headers=auth_header(ks_state_staff_without_write.email),
    )

    assert allowed.status_code == 201
    assert refused.status_code == 403
    assert refused.json() == {'code': 'FORBIDDEN', 'details': ['You need the write permission']}


def test_state_staff_uploading_for_a_state_they_do_not_work_in_returns_403(
    client, auth_header, route_db_session
):
    ks_state_staff_with_write = _make_ks_state_staff_with_permissions(
        client, route_db_session, ['write']
    )

    response = client.post(
        '/api/states/OK/documents',
        json=_build_upload_request_body(),
        headers=auth_header(ks_state_staff_with_write.email),
    )

    assert response.status_code == 403
    assert response.json() == {'code': 'FORBIDDEN', 'details': ['You have no access to OK']}


def test_a_document_not_yet_attached_to_a_record_returns_404_to_a_pa_who_did_not_upload_it(
    client, pa_auth_header, route_db_session
):
    uploader = _make_pa(client, route_db_session)
    another_pa = _make_pa(client, route_db_session)
    uploaded_document = client.post(
        _MY_DOCUMENTS_ENDPOINT,
        json=_build_upload_request_body(),
        headers=pa_auth_header(uploader.email),
    ).json()['data']['document']
    document_url = f'{_MY_DOCUMENTS_ENDPOINT}/{uploaded_document["id"]}'

    seen_by_uploader = client.get(document_url, headers=pa_auth_header(uploader.email))
    seen_by_another_pa = client.get(document_url, headers=pa_auth_header(another_pa.email))

    assert seen_by_uploader.status_code == 200
    assert seen_by_uploader.json() == {'data': uploaded_document}
    assert seen_by_another_pa.status_code == 404
    assert seen_by_another_pa.json() == {'code': 'NOT_FOUND', 'details': ['No such document']}


def test_an_unknown_document_id_returns_404(client, pa_auth_header, route_db_session):
    pa = _make_pa(client, route_db_session)

    response = client.get(
        f'{_MY_DOCUMENTS_ENDPOINT}/{uuid.uuid4()}', headers=pa_auth_header(pa.email)
    )

    assert response.status_code == 404
    assert response.json() == {'code': 'NOT_FOUND', 'details': ['No such document']}


def test_state_staff_can_read_the_details_of_a_document_they_uploaded(
    client, auth_header, route_db_session
):
    ks_state_staff = _make_ks_state_staff_with_permissions(
        client, route_db_session, ['read_private', 'write']
    )
    headers = auth_header(ks_state_staff.email)
    uploaded_document = client.post(
        '/api/states/KS/documents', json=_build_upload_request_body(), headers=headers
    ).json()['data']['document']

    response = client.get(f'/api/states/KS/documents/{uploaded_document["id"]}', headers=headers)

    assert response.status_code == 200
    assert response.json() == {'data': uploaded_document}


async def _make_unattached_document(session: AsyncSession, created_by: int) -> Document:
    """Insert a document that belongs to no record yet, uploaded by the user ``created_by``, and return it."""
    document = Document(
        kind='nccpa_certificate',
        file_name='c.pdf',
        content_type='application/pdf',
        size_bytes=1,
        storage_key=f'documents/{uuid.uuid4()}',
        created_by=created_by,
    )
    session.add(document)
    await session.flush()
    return document


async def test_attaching_a_document_sets_its_owner(db_session):
    practitioner = await make_practitioner(db_session)
    ctx = ChangeContext(user_id=practitioner.user_id, request_id=None)
    document = await _make_unattached_document(db_session, practitioner.user_id)

    await attach_document_to_owner(
        db_session,
        ctx,
        document,
        owner_type=DocumentOwnerType.PRACTITIONER,
        owner_id=practitioner.id,
    )

    assert (document.owner_type, document.owner_id) == ('practitioner', practitioner.id)


async def test_attaching_a_document_writes_its_new_owner_to_history(db_session):
    practitioner = await make_practitioner(db_session)
    ctx = ChangeContext(user_id=practitioner.user_id, request_id=None)
    document = await _make_unattached_document(db_session, practitioner.user_id)

    await attach_document_to_owner(
        db_session,
        ctx,
        document,
        owner_type=DocumentOwnerType.PRACTITIONER,
        owner_id=practitioner.id,
    )

    histories = await _fetch_document_history(db_session, document)
    assert [history.updated for history in histories] == [
        {'owner_type': 'practitioner', 'owner_id': practitioner.id}
    ]


async def test_cannot_attach_document_once_already_attached(db_session):
    practitioner = await make_practitioner(db_session)
    another_practitioner = await make_practitioner(db_session)
    ctx = ChangeContext(user_id=practitioner.user_id, request_id=None)
    document = await _make_unattached_document(db_session, practitioner.user_id)
    await attach_document_to_owner(
        db_session,
        ctx,
        document,
        owner_type=DocumentOwnerType.PRACTITIONER,
        owner_id=practitioner.id,
    )

    with pytest.raises(ValueError, match='already attached'):
        await attach_document_to_owner(
            db_session,
            ctx,
            document,
            owner_type=DocumentOwnerType.PRACTITIONER,
            owner_id=another_practitioner.id,
        )

    assert (document.owner_type, document.owner_id) == ('practitioner', practitioner.id)
