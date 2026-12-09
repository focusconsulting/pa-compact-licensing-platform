"""Record the result of each uploaded document's malware scan.

In AWS, GuardDuty Malware Protection scans every file uploaded to the documents bucket and
writes its result as a tag on the file's S3 object. The Worker runs ``check_document_scans``
in a loop of its own to read those tags. A document stays ``pending`` until the current
version of its file has a result; only ``clean`` documents can ever be downloaded.
"""

from __future__ import annotations

import logging
import time
from datetime import timedelta

from botocore.exceptions import BotoCoreError, ClientError
from sqlalchemy import func, or_
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlmodel import col, select

from licensing_api.context import get_system_context
from licensing_api.documents import first_bytes_match_content_type
from licensing_api.repo import history
from licensing_api.repo.base import utc_now
from licensing_api.repo.document import Document, ScanStatus
from licensing_api.repo.domain_event import EventType, emit_event
from licensing_api.storage import CurrentVersion, Storage

logger = logging.getLogger(__name__)

# GuardDuty scans within minutes; a document with no result by then never gets one, such as
# an upload link that was never used.
SCAN_TIMEOUT = timedelta(minutes=15)
# A pending document is looked at again after this long, so a few uploads do not keep the
# Worker calling S3 on every loop.
RECHECK_INTERVAL = timedelta(seconds=5)
# How much of a file is read to check its type: enough for the first bytes of every type, and
# for a CSV's first lines.
_FIRST_BYTES_TO_READ = 8192

# The scan status recorded for each value of GuardDuty's tag. Its other values (UNSUPPORTED,
# ACCESS_DENIED, FAILED) all mean the file was not shown to be safe, and are recorded as an error.
_SCAN_STATUS_BY_TAG_VALUE = {
    'NO_THREATS_FOUND': ScanStatus.CLEAN,
    'THREATS_FOUND': ScanStatus.INFECTED,
}


async def check_document_scans(
    session_factory: async_sessionmaker[AsyncSession], storage: Storage, *, batch_size: int = 20
) -> int:
    """Look for a scan result on up to ``batch_size`` pending documents, and return how many results were recorded."""
    recorded = 0
    for _ in range(batch_size):
        outcome = await _check_one_document_scan(session_factory, storage)
        if outcome is None:
            break
        recorded += outcome
    return recorded


async def _check_one_document_scan(
    session_factory: async_sessionmaker[AsyncSession], storage: Storage
) -> bool | None:
    """Check the next pending document for a scan result, in its own transaction.

    Returns True when a result was recorded, False when there is none yet or storage could
    not be read, and None when no document is waiting to be checked.
    """
    async with session_factory() as session, session.begin():
        due = (
            select(Document)
            .where(
                col(Document.scan_status) == ScanStatus.PENDING,
                or_(
                    col(Document.scan_checked_at).is_(None),
                    col(Document.scan_checked_at) <= func.now() - RECHECK_INTERVAL,
                ),
            )
            .order_by(col(Document.scan_checked_at).nulls_first(), col(Document.id))
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        document = (await session.scalars(due)).one_or_none()
        if document is None:
            return None
        log = {'document_id': str(document.public_id)}
        started = time.monotonic()
        try:
            current = await storage.get_current_version(document.storage_key)
            status, reason = await _decide_scan_result(storage, document, current)
        except (ClientError, BotoCoreError) as error:
            # Storage already logged the call; the document is looked at again later.
            logger.warning(
                'Document scan check failed',
                extra={**log, 'outcome': 'failed', 'error_type': type(error).__name__},
            )
            document.scan_checked_at = utc_now()
            return False
        if status is None:
            document.scan_checked_at = utc_now()
            return False

        ctx = await get_system_context(session)
        before = history.snapshot_entity(document)
        now = utc_now()
        document.scan_status = status
        document.scanned_at = now
        document.scan_checked_at = now
        document.scanned_version_id = current.version_id if current else None
        document.updated_by = ctx.user_id
        await history.write_history(session, ctx, document, before=before)
        await emit_event(
            session, ctx, EventType.DOCUMENT_SCANNED, document, {'scan_status': status}
        )
        duration_ms = round((time.monotonic() - started) * 1000)
        logger.info(
            'Document scanned',
            extra={**log, 'outcome': status, 'reason': reason, 'duration_ms': duration_ms},
        )
        return True


async def _decide_scan_result(
    storage: Storage, document: Document, current: CurrentVersion | None
) -> tuple[ScanStatus | None, str | None]:
    """Decide the scan status to record for ``document`` and, when it is not clean, the reason.

    ``current`` is the current version of the document's file in storage and its scan tag, or
    None when nothing was uploaded. Returns ``(None, None)`` when there is no result yet and
    the scan has not timed out.
    """
    if current is None or current.scan_status is None:
        if utc_now() - document.created_at >= SCAN_TIMEOUT:
            return ScanStatus.ERROR, 'timed_out' if current else 'never_uploaded'
        return None, None
    status = _SCAN_STATUS_BY_TAG_VALUE.get(current.scan_status, ScanStatus.ERROR)
    if status is not ScanStatus.CLEAN:
        return status, current.scan_status.lower()
    # Downloads serve only the version recorded here, so a document with no version ID cannot be
    # marked clean.
    if not current.version_id:
        return ScanStatus.ERROR, 'unversioned'
    first_bytes = await storage.read_first_bytes(
        document.storage_key, _FIRST_BYTES_TO_READ, version_id=current.version_id
    )
    # ``first_bytes`` is empty when the version was deleted after its tag was read. Without this
    # check, an empty file would pass as a CSV.
    if not first_bytes:
        return ScanStatus.ERROR, 'missing'
    if not first_bytes_match_content_type(document.content_type, first_bytes):
        return ScanStatus.ERROR, 'type_mismatch'
    return ScanStatus.CLEAN, None
