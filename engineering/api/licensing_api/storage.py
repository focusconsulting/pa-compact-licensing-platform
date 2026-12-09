"""A client for the bucket that holds uploaded documents: S3 in AWS, RustFS locally (ADR-0017).

Browsers upload and download files directly, through links the API signs. The API itself only
signs those links, reads the malware scan's tag, and reads the first bytes of a file to check
its type. ``boto3`` blocks while it waits for S3, so each call runs in a thread.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING
from urllib.parse import quote

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from licensing_api.config import Settings

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

logger = logging.getLogger(__name__)

# The name of the tag that GuardDuty Malware Protection writes its scan result to on each S3
# object. The local scanner writes the same tag.
SCAN_TAG_KEY = 'GuardDutyMalwareScanStatus'

# The error codes S3 gives for an object that does not exist: usually NoSuchKey, and 404 for
# some requests or when the caller may not list the bucket.
_MISSING_OBJECT_ERROR_CODES = frozenset({'NoSuchKey', '404'})


@dataclass(frozen=True)
class CurrentVersion:
    """The ID of an object's current version and the value of its scan tag, which is ``None`` until the scan writes one.

    An upload link can be used again until it expires, and each use makes a new version, so a
    scan result belongs to one version, not to the key.
    """

    version_id: str | None
    scan_status: str | None


@dataclass(frozen=True)
class PresignedUpload:
    """Where a browser POSTs one file, and the form fields it sends before the file."""

    url: str
    fields: dict[str, str]


class Storage:
    """Signs links for, and reads from, one bucket. The ``boto3`` client is thread-safe, so a process shares one instance."""

    def __init__(self, client: S3Client, bucket: str) -> None:
        self._client = client
        self._bucket = bucket

    def presign_upload(
        self, key: str, *, content_type: str, size_bytes: int, expires: timedelta
    ) -> PresignedUpload:
        """Sign a form that uploads one file to ``key``.

        The bucket accepts the upload only if the file is exactly ``size_bytes`` long and sent
        as ``content_type``, and only until ``expires`` has passed.
        """
        post = self._client.generate_presigned_post(
            self._bucket,
            key,
            Fields={'Content-Type': content_type},
            Conditions=[
                {'Content-Type': content_type},
                ['content-length-range', size_bytes, size_bytes],
            ],
            ExpiresIn=int(expires.total_seconds()),
        )
        return PresignedUpload(url=post['url'], fields=post['fields'])

    def presign_download(
        self, key: str, *, file_name: str, content_type: str, version_id: str, expires: timedelta
    ) -> str:
        """Sign and return a link that downloads one version of the object at ``key``, valid until ``expires`` has passed.

        The link makes the browser save the file as ``file_name`` rather than open it.
        """
        return self._client.generate_presigned_url(
            'get_object',
            Params={
                'Bucket': self._bucket,
                'Key': key,
                'VersionId': version_id,
                'ResponseContentDisposition': _attachment_content_disposition(file_name),
                'ResponseContentType': content_type,
            },
            ExpiresIn=int(expires.total_seconds()),
        )

    async def get_current_version(self, key: str) -> CurrentVersion | None:
        """Return the object's current version and scan tag, or ``None`` for a missing object."""

        def read_version_and_tag() -> CurrentVersion:
            response = self._client.get_object_tagging(Bucket=self._bucket, Key=key)
            status = next(
                (tag['Value'] for tag in response['TagSet'] if tag['Key'] == SCAN_TAG_KEY), None
            )
            return CurrentVersion(version_id=response.get('VersionId'), scan_status=status)

        return await self._call_s3('get_object_tagging', key, read_version_and_tag, missing=None)

    async def read_first_bytes(
        self, key: str, size: int, *, version_id: str | None = None
    ) -> bytes:
        """Return the first ``size`` bytes of a version of the object (the current one by default), or ``b''`` if it is missing."""

        def read_bytes() -> bytes:
            byte_range = f'bytes=0-{size - 1}'
            if version_id:
                response = self._client.get_object(
                    Bucket=self._bucket, Key=key, Range=byte_range, VersionId=version_id
                )
            else:
                response = self._client.get_object(Bucket=self._bucket, Key=key, Range=byte_range)
            return response['Body'].read()

        return await self._call_s3('get_object', key, read_bytes, missing=b'')

    async def _call_s3[T](
        self, operation: str, key: str, call: Callable[[], T], *, missing: T
    ) -> T:
        """Run ``call`` in a thread and log its outcome and duration; return ``missing`` when the object does not exist."""
        log: dict[str, object] = {'operation': operation, 'storage_key': key}
        started = time.monotonic()
        try:
            result = await asyncio.to_thread(call)
        except ClientError as error:
            code = error.response.get('Error', {}).get('Code', '')
            log['duration_ms'] = round((time.monotonic() - started) * 1000)
            if code in _MISSING_OBJECT_ERROR_CODES:
                logger.info('Storage call', extra={**log, 'outcome': 'missing'})
                return missing
            logger.warning(
                'Storage call failed', extra={**log, 'outcome': 'failed', 'error_code': code}
            )
            raise
        log['duration_ms'] = round((time.monotonic() - started) * 1000)
        logger.info('Storage call', extra={**log, 'outcome': 'ok'})
        return result


def _attachment_content_disposition(file_name: str) -> str:
    """Build the ``Content-Disposition`` header value that makes a browser save the file as ``file_name``.

    The value follows RFC 6266: a plain ASCII name for old browsers, then the exact name,
    percent-encoded as UTF-8.
    """
    fallback = ''.join(
        c if c.isascii() and c.isprintable() and c not in '"\\' else '_' for c in file_name
    )
    return f'attachment; filename="{fallback}"; filename*=UTF-8\'\'{quote(file_name, safe="")}'


def create_storage(settings: Settings) -> Storage:
    """Build the ``Storage`` for the documents bucket these settings name.

    When ``s3_endpoint_url`` is set (RustFS locally), the bucket name goes in the URL's path
    rather than its host name, which RustFS requires.

    Credentials come from boto3's own chain, never from settings: the task role in AWS, the
    standard ``AWS_*`` variables locally.
    """
    client = boto3.client(
        's3',
        endpoint_url=settings.s3_endpoint_url,
        region_name=settings.s3_region,
        config=Config(
            signature_version='s3v4',
            s3={'addressing_style': 'path' if settings.s3_endpoint_url else 'virtual'},
            connect_timeout=5,
            read_timeout=10,
            retries={'mode': 'standard', 'max_attempts': 3},
        ),
    )
    return Storage(client, settings.s3_documents_bucket)
