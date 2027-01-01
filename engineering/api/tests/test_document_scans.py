"""Recording the malware scan of each uploaded document.

In AWS, GuardDuty scans each uploaded file and writes the result as a tag on the file. These
tests write that tag themselves, on files in RustFS, the local stand-in for S3.
"""

import asyncio
import logging
import uuid
from collections import Counter
from datetime import timedelta

import pytest
from botocore.stub import Stubber
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.documents import first_bytes_match_content_type
from licensing_api.repo.base import utc_now
from licensing_api.repo.document import Document, ScanStatus, build_storage_key
from licensing_api.repo.domain_event import DomainEvent, EventType
from licensing_api.repo.history import DocumentHistory
from licensing_api.scans import RECHECK_INTERVAL, SCAN_TIMEOUT, check_document_scans
from licensing_api.storage import SCAN_TAG_KEY, CurrentVersion, Storage, create_storage
from tests.conftest import TEST_SETTINGS
from tests.factories import get_system_user_id

_PDF_FILE_CONTENT = b'%PDF-1.7 certificate'
_DOCUMENTS_BUCKET = TEST_SETTINGS.s3_documents_bucket


def _write_scan_result_tag(storage: Storage, storage_key: str, scan_result: str) -> None:
    """Tag the current version of a stored file with ``scan_result``, as GuardDuty does when it has scanned a file."""
    storage._client.put_object_tagging(
        Bucket=_DOCUMENTS_BUCKET,
        Key=storage_key,
        Tagging={'TagSet': [{'Key': SCAN_TAG_KEY, 'Value': scan_result}]},
    )


async def _make_pending_document(
    session: AsyncSession,
    storage: Storage,
    *,
    file_content: bytes = _PDF_FILE_CONTENT,
    content_type: str = 'application/pdf',
    scan_result: str | None = None,
    uploaded: bool = True,
    age: timedelta = timedelta(0),
) -> tuple[Document, str | None]:
    """Insert a document whose scan is pending and, unless ``uploaded`` is False, store its file.

    ``scan_result`` is the tag GuardDuty would write on the file, and ``age`` is how long ago
    the document was created. Returns the document and the version ID storage gave its file,
    or None when no file was stored.
    """
    public_id = uuid.uuid4()
    storage_key = build_storage_key(public_id)
    version_id = None
    if uploaded:
        version_id = storage._client.put_object(
            Bucket=_DOCUMENTS_BUCKET, Key=storage_key, Body=file_content, ContentType=content_type
        )['VersionId']
        if scan_result:
            _write_scan_result_tag(storage, storage_key, scan_result)
    document = Document(
        public_id=public_id,
        kind='proof',
        file_name='proof.pdf',
        content_type=content_type,
        size_bytes=len(file_content),
        storage_key=storage_key,
        created_by=await get_system_user_id(session),
        created_at=utc_now() - age,
    )
    session.add(document)
    await session.flush()
    return document, version_id


@pytest.mark.parametrize(
    ('scan_result', 'status', 'reason'),
    [
        ('NO_THREATS_FOUND', ScanStatus.CLEAN, None),
        ('THREATS_FOUND', ScanStatus.INFECTED, 'threats_found'),
        ('UNSUPPORTED', ScanStatus.ERROR, 'unsupported'),
        ('ACCESS_DENIED', ScanStatus.ERROR, 'access_denied'),
        ('FAILED', ScanStatus.ERROR, 'failed'),
    ],
)
async def test_each_guardduty_scan_result_is_recorded_as_the_documents_scan_status(
    db_session, rolled_back_sessions, storage, caplog, scan_result, status, reason
):
    document, version_id = await _make_pending_document(
        db_session, storage, scan_result=scan_result
    )

    with caplog.at_level(logging.INFO, logger='licensing_api.scans'):
        recorded = await check_document_scans(rolled_back_sessions, storage, batch_size=1)
    await db_session.refresh(document)

    assert recorded == 1
    assert (document.scan_status, document.scanned_version_id) == (status, version_id)
    assert document.scanned_at is not None
    record = caplog.records[-1]
    assert (record.getMessage(), record.__dict__['outcome'], record.__dict__['reason']) == (
        'Document scanned',
        status,
        reason,
    )


async def test_a_clean_file_whose_first_bytes_do_not_match_its_content_type_is_recorded_as_an_error(
    db_session, rolled_back_sessions, storage, caplog
):
    # "MZ" is how a Windows program starts, not a PDF.
    document, version_id = await _make_pending_document(
        db_session,
        storage,
        file_content=b'MZ not a pdf',
        content_type='application/pdf',
        scan_result='NO_THREATS_FOUND',
    )

    with caplog.at_level(logging.INFO, logger='licensing_api.scans'):
        recorded = await check_document_scans(rolled_back_sessions, storage, batch_size=1)
    await db_session.refresh(document)

    assert recorded == 1
    assert (document.scan_status, document.scanned_version_id) == (ScanStatus.ERROR, version_id)
    assert caplog.records[-1].__dict__['reason'] == 'type_mismatch'


async def test_recording_a_scan_result_writes_one_row_of_document_history(
    db_session, rolled_back_sessions, storage
):
    document, version_id = await _make_pending_document(
        db_session, storage, scan_result='THREATS_FOUND'
    )

    await check_document_scans(rolled_back_sessions, storage, batch_size=1)

    [history_row] = (
        await db_session.scalars(
            select(DocumentHistory).where(col(DocumentHistory.entity_id) == document.id)
        )
    ).all()
    assert history_row.updated is not None
    # The row holds the new value of each column the scan changed.
    assert sorted(history_row.updated) == [
        'scan_checked_at',
        'scan_status',
        'scanned_at',
        'scanned_version_id',
    ]
    assert (history_row.updated['scan_status'], history_row.updated['scanned_version_id']) == (
        'infected',
        version_id,
    )


async def test_recording_a_scan_result_emits_a_document_scanned_event(
    db_session, rolled_back_sessions, storage
):
    document, _ = await _make_pending_document(db_session, storage, scan_result='THREATS_FOUND')

    await check_document_scans(rolled_back_sessions, storage, batch_size=1)

    events = (
        await db_session.scalars(
            select(DomainEvent).where(
                col(DomainEvent.aggregate_type) == 'documents',
                col(DomainEvent.aggregate_id) == document.id,
            )
        )
    ).all()
    assert [(event.type, event.payload) for event in events] == [
        (EventType.DOCUMENT_SCANNED, {'scan_status': 'infected'})
    ]


async def test_a_file_replaced_after_its_scan_stays_pending_until_the_new_version_is_scanned(
    db_session, rolled_back_sessions, storage
):
    document, _ = await _make_pending_document(db_session, storage, scan_result='NO_THREATS_FOUND')
    # The upload link is used a second time before the Worker looks. Storage keeps the new file
    # as a new version, which has no scan result yet.
    replacement_version_id = storage._client.put_object(
        Bucket=_DOCUMENTS_BUCKET,
        Key=document.storage_key,
        Body=_PDF_FILE_CONTENT,
        ContentType='application/pdf',
    )['VersionId']

    await check_document_scans(rolled_back_sessions, storage, batch_size=1)
    await db_session.refresh(document)
    assert (document.scan_status, document.scanned_version_id) == (ScanStatus.PENDING, None)

    _write_scan_result_tag(storage, document.storage_key, 'NO_THREATS_FOUND')
    # Cleared so that the document is due for another check without waiting.
    document.scan_checked_at = None
    await db_session.flush()
    await check_document_scans(rolled_back_sessions, storage, batch_size=1)
    await db_session.refresh(document)
    assert (document.scan_status, document.scanned_version_id) == (
        ScanStatus.CLEAN,
        replacement_version_id,
    )


async def test_a_document_is_not_rechecked_until_due(
    db_session, rolled_back_sessions, storage, monkeypatch
):
    """A document with no scan result yet is looked up in storage again only after ``RECHECK_INTERVAL``."""
    document, _ = await _make_pending_document(db_session, storage, scan_result=None)
    storage_lookups = 0
    get_current_version = storage.get_current_version

    async def count_then_get_current_version(storage_key: str) -> CurrentVersion | None:
        nonlocal storage_lookups
        storage_lookups += 1
        return await get_current_version(storage_key)

    monkeypatch.setattr(storage, 'get_current_version', count_then_get_current_version)

    assert await check_document_scans(rolled_back_sessions, storage, batch_size=1) == 0
    await db_session.refresh(document)
    assert storage_lookups == 1
    assert (document.scan_status, document.scanned_at) == (ScanStatus.PENDING, None)
    assert document.scan_checked_at is not None

    assert await check_document_scans(rolled_back_sessions, storage, batch_size=1) == 0
    assert storage_lookups == 1, 'not due yet, so storage is not asked again'

    # Move the last check back as if the interval had passed. The extra minute allows for the
    # database comparing against the time this test's transaction began.
    document.scan_checked_at -= RECHECK_INTERVAL + timedelta(minutes=1)
    await db_session.flush()
    assert await check_document_scans(rolled_back_sessions, storage, batch_size=1) == 0
    assert storage_lookups == 2


@pytest.mark.parametrize(
    ('uploaded', 'reason'),
    [(True, 'timed_out'), (False, 'never_uploaded')],
    ids=['file_uploaded_but_never_scanned', 'file_never_uploaded'],
)
async def test_a_document_with_no_scan_result_after_the_scan_timeout_is_recorded_as_an_error(
    db_session, rolled_back_sessions, storage, caplog, uploaded, reason
):
    document, _ = await _make_pending_document(
        db_session, storage, uploaded=uploaded, age=SCAN_TIMEOUT + timedelta(seconds=1)
    )

    with caplog.at_level(logging.INFO, logger='licensing_api.scans'):
        await check_document_scans(rolled_back_sessions, storage, batch_size=1)
    await db_session.refresh(document)

    assert document.scan_status == ScanStatus.ERROR
    assert caplog.records[-1].__dict__['reason'] == reason


async def test_a_document_whose_file_was_never_uploaded_stays_pending_before_the_scan_timeout(
    db_session, rolled_back_sessions, storage
):
    document, _ = await _make_pending_document(
        db_session, storage, uploaded=False, age=SCAN_TIMEOUT - timedelta(minutes=1)
    )

    await check_document_scans(rolled_back_sessions, storage, batch_size=1)
    await db_session.refresh(document)

    assert document.scan_status == ScanStatus.PENDING


def _create_storage_reporting_a_clean_file(
    monkeypatch: pytest.MonkeyPatch, *, version_id: str | None, first_bytes: bytes
) -> Storage:
    """Return a storage client that reports every file as scanned clean, with this version ID and these first bytes."""
    storage = create_storage(TEST_SETTINGS)

    async def get_current_version(storage_key: str) -> CurrentVersion:
        return CurrentVersion(version_id=version_id, scan_status='NO_THREATS_FOUND')

    async def read_first_bytes(
        storage_key: str, size: int, *, version_id: str | None = None
    ) -> bytes:
        return first_bytes

    monkeypatch.setattr(storage, 'get_current_version', get_current_version)
    monkeypatch.setattr(storage, 'read_first_bytes', read_first_bytes)
    return storage


async def test_a_clean_file_with_no_version_id_is_recorded_as_an_error(
    db_session, rolled_back_sessions, storage, caplog, monkeypatch
):
    """A download serves the one version that was scanned, so a file that storage gives no version ID cannot be marked clean."""
    document, _ = await _make_pending_document(
        db_session, storage, file_content=b'a,b\n', content_type='text/csv'
    )
    unversioned_storage = _create_storage_reporting_a_clean_file(
        monkeypatch, version_id=None, first_bytes=b'a,b\n'
    )

    with caplog.at_level(logging.INFO, logger='licensing_api.scans'):
        await check_document_scans(rolled_back_sessions, unversioned_storage, batch_size=1)
    await db_session.refresh(document)

    assert document.scan_status == ScanStatus.ERROR
    assert caplog.records[-1].__dict__['reason'] == 'unversioned'


async def test_a_clean_file_whose_scanned_version_was_deleted_is_recorded_as_an_error(
    db_session, rolled_back_sessions, storage, caplog, monkeypatch
):
    """Storage returns no bytes for a version deleted after its scan result was read. Without this check, the empty read would pass as a valid CSV."""
    document, _ = await _make_pending_document(
        db_session, storage, file_content=b'a,b\n', content_type='text/csv'
    )
    storage_missing_the_version = _create_storage_reporting_a_clean_file(
        monkeypatch, version_id='v1', first_bytes=b''
    )

    with caplog.at_level(logging.INFO, logger='licensing_api.scans'):
        await check_document_scans(rolled_back_sessions, storage_missing_the_version, batch_size=1)
    await db_session.refresh(document)

    assert document.scan_status == ScanStatus.ERROR
    assert caplog.records[-1].__dict__['reason'] == 'missing'


async def test_a_storage_error_leaves_the_document_pending(
    db_session, rolled_back_sessions, storage, caplog
):
    document, _ = await _make_pending_document(db_session, storage)
    failing_storage = create_storage(TEST_SETTINGS)

    with (
        Stubber(failing_storage._client) as stubber,
        caplog.at_level(logging.WARNING, logger='licensing_api.scans'),
    ):
        # SlowDown is the error S3 returns when it is sent too many requests.
        stubber.add_client_error('get_object_tagging', service_error_code='SlowDown')
        recorded = await check_document_scans(rolled_back_sessions, failing_storage, batch_size=1)
    await db_session.refresh(document)

    assert recorded == 0
    assert document.scan_status == ScanStatus.PENDING
    assert document.scan_checked_at is not None
    assert (caplog.records[-1].getMessage(), caplog.records[-1].__dict__['outcome']) == (
        'Document scan check failed',
        'failed',
    )


async def test_two_workers_checking_together_record_each_scan_result_once(
    committed_sessions, storage
):
    """Two Workers check scans at the same time, and each document's result is recorded by only one of them.

    Unlike the tests above, this one commits its rows, because one Worker skips a document
    only while another Worker's transaction holds it. Its documents and their history stay in
    the local database afterwards: history rows cannot be deleted.
    """
    async with committed_sessions() as session, session.begin():
        documents = [
            (await _make_pending_document(session, storage, scan_result='NO_THREATS_FOUND'))[0]
            for _ in range(4)
        ]
    document_ids = [document.id for document in documents]

    recorded_by_each_worker = await asyncio.gather(
        check_document_scans(committed_sessions, storage),
        check_document_scans(committed_sessions, storage),
    )

    # At least 4, not exactly 4: the Workers also record any other pending document in the local
    # database, such as one uploaded through a locally running API. The history rows below show
    # that each of this test's documents was recorded exactly once.
    assert sum(recorded_by_each_worker) >= 4
    async with committed_sessions() as session:
        statuses = (
            await session.scalars(
                select(col(Document.scan_status)).where(col(Document.id).in_(document_ids))
            )
        ).all()
        history_document_ids = (
            await session.scalars(
                select(col(DocumentHistory.entity_id)).where(
                    col(DocumentHistory.entity_id).in_(document_ids)
                )
            )
        ).all()
    assert statuses == [ScanStatus.CLEAN] * 4
    assert Counter(history_document_ids) == Counter(document_ids)


@pytest.mark.parametrize(
    ('content_type', 'first_bytes', 'matches'),
    [
        ('image/png', b'\x89PNG\r\n\x1a\n...', True),
        ('image/jpeg', b'\xff\xd8\xff\xe0', True),
        ('image/jpeg', b'GIF89a', False),
        (
            'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
            b'PK\x03\x04',
            True,
        ),
        ('text/csv', 'name,état\n'.encode(), True),
        ('text/csv', 'é'.encode()[:1], True),
        ('text/csv', b'a,b\n\x00', False),
        ('text/csv', b'\xff\xfe', False),
    ],
    ids=[
        'png',
        'jpeg',
        'gif_sent_as_jpeg',
        'docx',
        'csv',
        'csv_cut_off_mid_character',
        'csv_with_a_nul_byte',
        'csv_that_is_not_utf8',
    ],
)
def test_first_bytes_match_content_type_is_true_only_for_bytes_that_begin_a_file_of_that_type(
    content_type, first_bytes, matches
):
    assert first_bytes_match_content_type(content_type, first_bytes) is matches
