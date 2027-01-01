"""The documents bucket, against RustFS: what a presigned link lets a browser do, and what it refuses."""

import logging
import uuid
from datetime import timedelta

import httpx
import pytest
from botocore.exceptions import ClientError
from botocore.stub import Stubber

from licensing_api.config import Settings
from licensing_api.storage import SCAN_TAG_KEY, CurrentVersion, Storage, create_storage
from tests.conftest import TEST_SETTINGS

_LINK_LIFETIME = timedelta(minutes=1)


def _new_object_key() -> str:
    return f'tests/{uuid.uuid4()}'


def _upload_through_presigned_link(
    storage: Storage,
    key: str,
    body: bytes,
    *,
    declared_size: int,
    declared_content_type: str,
    sent_content_type: str | None = None,
) -> httpx.Response:
    """Ask for an upload link for a file of the declared size and type, and post ``body`` to it as a browser would.

    The upload is sent with the declared content type unless ``sent_content_type`` gives another.
    """
    upload = storage.presign_upload(
        key, content_type=declared_content_type, size_bytes=declared_size, expires=_LINK_LIFETIME
    )
    content_type = sent_content_type or declared_content_type
    fields = {**upload.fields, 'Content-Type': content_type}
    return httpx.post(upload.url, data=fields, files={'file': ('f', body, content_type)})


def _upload_ten_byte_pdf(storage: Storage, key: str, body: bytes) -> httpx.Response:
    return _upload_through_presigned_link(
        storage, key, body, declared_size=10, declared_content_type='application/pdf'
    )


def test_an_upload_of_the_declared_size_and_type_returns_204(storage):
    response = _upload_through_presigned_link(
        storage,
        _new_object_key(),
        b'%PDF-1.7 x',
        declared_size=10,
        declared_content_type='application/pdf',
    )

    assert response.status_code == 204


@pytest.mark.parametrize(
    ('size', 'error_code'),
    [(9, 'EntityTooSmall'), (11, 'EntityTooLarge')],
    ids=['one-byte-smaller', 'one-byte-larger'],
)
def test_an_upload_not_of_the_declared_size_returns_400(storage, size, error_code):
    response = _upload_through_presigned_link(
        storage,
        _new_object_key(),
        b'x' * size,
        declared_size=10,
        declared_content_type='application/pdf',
    )

    assert response.status_code == 400
    assert f'<Code>{error_code}</Code>' in response.text


async def test_an_upload_sent_with_another_content_type_is_refused_and_nothing_is_stored(storage):
    key = _new_object_key()
    response = _upload_through_presigned_link(
        storage,
        key,
        b'x' * 10,
        declared_size=10,
        declared_content_type='application/pdf',
        sent_content_type='text/html',
    )

    # S3 answers 403 and RustFS 400; either way nothing is stored.
    assert response.status_code in (400, 403)
    assert await storage.read_first_bytes(key, 1) == b''


async def test_a_download_link_serves_the_named_version_as_an_attachment_with_its_file_name(
    storage,
):
    key = _new_object_key()
    _upload_ten_byte_pdf(storage, key, b'%PDF-1.7 x')
    current = await storage.get_current_version(key)
    assert current is not None and current.version_id is not None
    _upload_ten_byte_pdf(storage, key, b'%PDF-1.7 y')

    url = storage.presign_download(
        key,
        file_name='Ordre "final" é.pdf',
        content_type='application/pdf',
        version_id=current.version_id,
        expires=_LINK_LIFETIME,
    )
    response = httpx.get(url)

    assert response.content == b'%PDF-1.7 x'
    assert response.headers['content-type'] == 'application/pdf'
    assert response.headers['content-disposition'] == (
        'attachment; filename="Ordre _final_ _.pdf"; '
        "filename*=UTF-8''Ordre%20%22final%22%20%C3%A9.pdf"
    )


async def test_a_scan_tag_on_one_version_is_not_reported_for_the_version_that_replaces_it(storage):
    key = _new_object_key()
    _upload_ten_byte_pdf(storage, key, b'%PDF-1.7 x')

    before = await storage.get_current_version(key)
    assert before is not None
    assert before.scan_status is None
    storage._client.put_object_tagging(
        Bucket='documents',
        Key=key,
        Tagging={
            'TagSet': [
                {'Key': 'other', 'Value': 'x'},
                {'Key': SCAN_TAG_KEY, 'Value': 'NO_THREATS_FOUND'},
            ]
        },
    )
    scanned = await storage.get_current_version(key)
    assert scanned == CurrentVersion(version_id=before.version_id, scan_status='NO_THREATS_FOUND')

    # The file is uploaded again under the same key: a new, unscanned version.
    _upload_ten_byte_pdf(storage, key, b'%PDF-1.7 y')
    replaced = await storage.get_current_version(key)

    assert replaced is not None
    assert replaced.version_id != before.version_id
    assert replaced.scan_status is None


async def test_a_storage_call_is_logged_with_its_operation_outcome_and_duration(storage, caplog):
    key = _new_object_key()
    _upload_ten_byte_pdf(storage, key, b'%PDF-1.7 x')

    with caplog.at_level(logging.INFO, logger='licensing_api.storage'):
        await storage.get_current_version(key)

    record = caplog.records[-1]
    assert (record.message, record.__dict__['outcome'], record.__dict__['operation']) == (
        'Storage call',
        'ok',
        'get_object_tagging',
    )
    assert record.__dict__['duration_ms'] >= 0


async def test_read_first_bytes_returns_the_start_of_the_current_version_or_of_the_version_named(
    storage,
):
    # The scan uses these bytes to check that a file starts like its declared type.
    key = _new_object_key()
    _upload_ten_byte_pdf(storage, key, b'%PDF-1.7 x')
    first = await storage.get_current_version(key)
    assert first is not None
    _upload_ten_byte_pdf(storage, key, b'PK\x03\x04 docx!')

    assert await storage.read_first_bytes(key, 5) == b'PK\x03\x04 '
    assert await storage.read_first_bytes(key, 5, version_id=first.version_id) == b'%PDF-'


async def test_get_current_version_returns_none_for_a_key_with_no_object_and_logs_it_as_missing(
    storage, caplog
):
    with caplog.at_level(logging.INFO, logger='licensing_api.storage'):
        assert await storage.get_current_version(_new_object_key()) is None

    assert [record.__dict__['outcome'] for record in caplog.records] == ['missing']


async def test_read_first_bytes_returns_no_bytes_for_a_key_with_no_object_and_logs_it_as_missing(
    storage, caplog
):
    with caplog.at_level(logging.INFO, logger='licensing_api.storage'):
        assert await storage.read_first_bytes(_new_object_key(), 5) == b''

    assert [record.__dict__['outcome'] for record in caplog.records] == ['missing']


async def test_an_access_denied_error_is_logged_as_failed_and_raised(caplog):
    storage = create_storage(TEST_SETTINGS)

    with (
        Stubber(storage._client) as stubber,
        caplog.at_level(logging.WARNING, logger='licensing_api.storage'),
        pytest.raises(ClientError),
    ):
        stubber.add_client_error('get_object_tagging', service_error_code='AccessDenied')
        await storage.get_current_version('anything')

    record = caplog.records[-1]
    assert (record.__dict__['outcome'], record.__dict__['error_code']) == ('failed', 'AccessDenied')


@pytest.mark.parametrize(
    ('endpoint', 'style'),
    [('http://localhost:9300', 'path'), (None, 'virtual')],
    ids=['custom-endpoint', 'no-endpoint'],
)
def test_a_custom_endpoint_is_addressed_by_path_and_s3_itself_by_host(endpoint, style):
    # RustFS, the local stand-in for S3, is reached at a custom endpoint and expects the bucket
    # in the path. S3 itself expects the bucket in the host name.
    storage = create_storage(Settings(s3_endpoint_url=endpoint))

    # botocore's type stubs do not declare the s3 attribute of Config.
    assert storage._client.meta.config.s3 == {'addressing_style': style}  # pyright: ignore[reportAttributeAccessIssue]
