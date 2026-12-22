"""Checks on the documents a PA uploaded before a route attaches them to a record."""

from __future__ import annotations

from collections.abc import Collection
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.errors import AppError, ErrorCode
from licensing_api.repo.document import Document, ScanStatus
from licensing_api.repo.user import User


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
