"""Checks on the documents a PA uploaded before a route attaches them to a record."""

from __future__ import annotations

from collections.abc import Collection
from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.errors import AppError, ErrorCode
from licensing_api.repo.document import Document, ScanStatus
from licensing_api.repo.user import User

# The kind the client gives the document a PA uploads in reply to a state's request for
# information on their application.
INFORMATION_RESPONSE_KIND = 'information_response'


async def get_clean_unattached_uploads(
    session: AsyncSession, caller: User, document_ids: Collection[UUID]
) -> list[Document]:
    """Return the caller's documents with these IDs, which the route is about to attach.

    Raises ``404 NOT_FOUND`` unless every ID is a document the caller uploaded that is not
    attached to a record yet, and ``409 DOCUMENT_NOT_CLEAN`` when the malware scan of any of
    them has not finished or did not find it clean.
    """
    if not document_ids:
        return []
    statement = select(Document).where(
        col(Document.public_id).in_(document_ids),
        col(Document.created_by) == caller.id,
        col(Document.owner_type).is_(None),
        col(Document.uploaded_in_state).is_(None),
    )
    documents = list((await session.scalars(statement)).all())
    if len(documents) != len(set(document_ids)):
        raise AppError(404, ErrorCode.NotFound, ['No such document'])
    unclean = [d.file_name for d in documents if d.scan_status != ScanStatus.CLEAN]
    if unclean:
        raise AppError(409, ErrorCode.DocumentNotClean, unclean)
    return documents


async def get_information_response_upload(
    session: AsyncSession, caller: User, request_saved_at: datetime
) -> Document | None:
    """Return the document the caller uploaded in reply to a state's request for information, or None when they uploaded none.

    ``request_saved_at`` is when the request was saved. The reply takes one document, so this is
    the newest one of kind ``information_response`` that the caller uploaded since then and
    that is not attached to a record. An older one is a file the caller replaced. The
    document's malware scan may be unfinished, or may have refused the file.
    """
    statement = (
        select(Document)
        .where(
            col(Document.created_by) == caller.id,
            col(Document.kind) == INFORMATION_RESPONSE_KIND,
            col(Document.created_at) > request_saved_at,
            col(Document.owner_type).is_(None),
            col(Document.uploaded_in_state).is_(None),
        )
        .order_by(col(Document.created_at).desc(), col(Document.id).desc())
        .limit(1)
    )
    return (await session.scalars(statement)).one_or_none()
