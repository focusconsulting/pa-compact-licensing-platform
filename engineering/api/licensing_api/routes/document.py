"""Routes for documents: create an upload link, cancel an upload, read a document's details, and create a download link.

The browser uploads the file straight to the bucket with the link a ``POST`` returns, so the
file's contents never pass through the API. A new document is ``pending`` until the Worker
records the result of its malware scan, or until the PA who uploaded it cancels the upload.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Path
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import ColumnElement
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.consts import StateCodeInPath
from licensing_api.context import ChangeContext, get_change_context
from licensing_api.dependencies import get_db_session, get_storage
from licensing_api.documents import (
    DOWNLOAD_LINK_LIFETIME,
    FILE_EXTENSIONS_BY_TYPE,
    MAX_DOCUMENT_BYTES,
    UPLOAD_LINK_LIFETIME,
    DocumentType,
)
from licensing_api.errors import AppError, ErrorCode
from licensing_api.permissions import Permission, require
from licensing_api.repo import audit_log, history
from licensing_api.repo.base import utc_now
from licensing_api.repo.document import Document, ScanStatus, build_storage_key
from licensing_api.repo.document_scope import (
    documents_visible_to_commission,
    documents_visible_to_practitioner,
    documents_visible_to_state,
)
from licensing_api.repo.domain_event import EventType, emit_event
from licensing_api.repo.practitioner import Practitioner
from licensing_api.repo.user import User
from licensing_api.responses import Data, example
from licensing_api.storage import Storage

me = APIRouter(prefix='/documents')
states = APIRouter(prefix='/documents')
commission = APIRouter(prefix='/documents')

DocumentId = Annotated[UUID, Path(description="The document's ID")]

_EXAMPLE_ID = UUID('0b9c7a52-4f1e-4d38-9f43-2a5d6f1c8e70')
_EXAMPLE_CREATED_AT = datetime.fromisoformat('2026-11-05T15:04:05Z')
_DOCUMENT_EXAMPLE = {
    'id': _EXAMPLE_ID,
    'file_name': 'nccpa-certificate.pdf',
    'content_type': DocumentType.PDF,
    'size_bytes': 482113,
    'kind': 'nccpa_certificate',
    'scan_status': ScanStatus.PENDING,
    'created_at': _EXAMPLE_CREATED_AT,
}
_FORM_EXAMPLE = {
    'url': 'https://example-documents.s3.amazonaws.com/',
    'fields': {'key': f'documents/{_EXAMPLE_ID}', 'Content-Type': DocumentType.PDF},
    'expires_at': _EXAMPLE_CREATED_AT,
}


class DocumentUploadIn(BaseModel):
    """The file the browser is about to upload. The bucket refuses any other size or type."""

    model_config = ConfigDict(
        extra='forbid',
        json_schema_extra=example(
            file_name='nccpa-certificate.pdf',
            content_type=DocumentType.PDF,
            size_bytes=482113,
            kind='nccpa_certificate',
        ),
    )

    file_name: str = Field(min_length=1, max_length=255, pattern=r'^[^/\\\x00-\x1f\x7f]+$')
    content_type: DocumentType
    size_bytes: int = Field(ge=1, le=MAX_DOCUMENT_BYTES)
    # Free text until the Commission decides which documents an application needs.
    kind: str = Field(pattern=r'^[a-z][a-z0-9_]{0,49}$')

    @model_validator(mode='after')
    def _extension_matches_type(self) -> DocumentUploadIn:
        if not self.file_name.lower().endswith(FILE_EXTENSIONS_BY_TYPE[self.content_type]):
            raise ValueError(
                f'file_name must end in {" or ".join(FILE_EXTENSIONS_BY_TYPE[self.content_type])} '
                f'for {self.content_type}'
            )
        return self


class DocumentOut(BaseModel):
    """A document's details. ``scan_status`` is ``clean`` once it may be downloaded."""

    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
        json_schema_extra=example(**_DOCUMENT_EXAMPLE),
    )

    id: UUID = Field(validation_alias='public_id')
    file_name: str
    content_type: str
    size_bytes: int
    kind: str
    scan_status: ScanStatus
    created_at: datetime


class UploadForm(BaseModel):
    """POST the ``fields`` and then the file, as ``multipart/form-data`` field ``file``, to ``url``."""

    model_config = ConfigDict(json_schema_extra=example(**_FORM_EXAMPLE))

    url: str
    fields: dict[str, str]
    expires_at: datetime


class DocumentDownload(BaseModel):
    """A link that downloads the document's scanned file; it expires at ``expires_at``."""

    model_config = ConfigDict(
        json_schema_extra=example(
            url=f'https://example-documents.s3.amazonaws.com/documents/{_EXAMPLE_ID}?versionId=1',
            expires_at=_EXAMPLE_CREATED_AT,
        )
    )

    url: str
    expires_at: datetime


class DocumentUpload(BaseModel):
    """The new ``pending`` document and the form that uploads its file."""

    model_config = ConfigDict(
        json_schema_extra=example(document=_DOCUMENT_EXAMPLE, upload=_FORM_EXAMPLE)
    )

    document: DocumentOut
    upload: UploadForm


_UPLOAD_DESCRIPTION = (
    'Creates a `pending` document and returns a form, valid for five minutes, that uploads '
    'exactly `size_bytes` of `content_type` straight to storage. The file is scanned for '
    'malware before anyone can download it.'
)


@me.post(
    '',
    status_code=201,
    name='Upload my document',
    description=_UPLOAD_DESCRIPTION,
)
async def upload_my_document(
    body: DocumentUploadIn,
    _caller: Annotated[User, require(Permission.MANAGE_OWN_RECORD)],
    ctx: Annotated[ChangeContext, Depends(get_change_context)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    storage: Annotated[Storage, Depends(get_storage)],
) -> Data[DocumentUpload]:
    """Create a document for the caller and return the form that uploads its file.

    The document belongs to no record until an application the PA submits attaches it.
    """
    return Data(
        data=await _create_document_and_upload_form(
            session, ctx, storage, body, uploaded_in_state=None
        )
    )


@states.post(
    '',
    status_code=201,
    name="Upload a state's document",
    description=_UPLOAD_DESCRIPTION,
)
async def upload_state_document(
    state_code: StateCodeInPath,
    body: DocumentUploadIn,
    _caller: Annotated[User, require(Permission.WRITE, state_param='state_code')],
    ctx: Annotated[ChangeContext, Depends(get_change_context)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    storage: Annotated[Storage, Depends(get_storage)],
) -> Data[DocumentUpload]:
    """Create a document for a state's staff member, such as an order to attach to an adverse action, and return the form that uploads its file."""
    return Data(
        data=await _create_document_and_upload_form(
            session, ctx, storage, body, uploaded_in_state=state_code
        )
    )


_CANCEL_UPLOAD_DESCRIPTION = (
    "Records that the file of one of the caller's `pending` documents is not wanted, such as "
    'when the upload to storage failed part-way. The document becomes `error` at once, where '
    'it would otherwise stay `pending` for 15 minutes, and can never be downloaded. '
    '`409 INVALID_TRANSITION` when the malware scan has already finished.'
)


@me.post(
    '/{document_id}/cancel-upload',
    name='Cancel my upload',
    description=_CANCEL_UPLOAD_DESCRIPTION,
)
async def cancel_my_upload(
    document_id: DocumentId,
    caller: Annotated[User, require(Permission.MANAGE_OWN_RECORD)],
    ctx: Annotated[ChangeContext, Depends(get_change_context)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Data[DocumentOut]:
    """Record one of the caller's pending documents as ``error``, so the client stops waiting for its malware scan.

    The browser calls this when its upload to storage fails, and when the PA removes a file
    that is still being checked. The document and anything that reached storage are kept,
    because a document is never deleted.
    """
    # The row is locked so that the Worker, which skips a locked document, cannot record a scan
    # result for it at the same moment.
    document = await _find_document_in_scope(
        session,
        document_id,
        await _documents_visible_to_caller(session, caller),
        lock_document_row=True,
    )
    # A pending document is always an upload that is not attached to a record: only a clean
    # document is ever attached.
    if document.scan_status != ScanStatus.PENDING:
        raise AppError(
            409,
            ErrorCode.InvalidTransition,
            [f'The upload cannot be cancelled: its malware scan is {document.scan_status}'],
        )
    before = history.snapshot_entity(document)
    now = utc_now()
    document.scan_status = ScanStatus.ERROR
    document.scanned_at = now
    document.scan_checked_at = now
    document.updated_by = ctx.user_id
    await history.write_history(session, ctx, document, before=before)
    await emit_event(session, ctx, EventType.DOCUMENT_UPLOAD_CANCELLED, document)
    await session.commit()
    return Data(data=DocumentOut.model_validate(document))


_DETAILS_DESCRIPTION = "A document's details, including whether its malware scan has finished."
_DOWNLOAD_DESCRIPTION = (
    'A link, valid for one minute, that downloads the document as a file. Only a document whose '
    'malware scan found it clean can be downloaded; `409 DOCUMENT_NOT_CLEAN` otherwise.'
)


@me.get('/{document_id}', name='Get my document', description=_DETAILS_DESCRIPTION)
async def get_my_document(
    document_id: DocumentId,
    caller: Annotated[User, require(Permission.MANAGE_OWN_RECORD)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Data[DocumentOut]:
    """Return the details of one of the caller's own documents, or of one they uploaded and have not attached yet."""
    document = await _find_document_in_scope(
        session, document_id, await _documents_visible_to_caller(session, caller)
    )
    return Data(data=DocumentOut.model_validate(document))


# One download route for each kind of caller, because a route's path decides its permission
# check, and a staff download is audited while a PA's own is not.
@me.get('/{document_id}/download', name='Download my document', description=_DOWNLOAD_DESCRIPTION)
async def download_my_document(
    document_id: DocumentId,
    caller: Annotated[User, require(Permission.MANAGE_OWN_RECORD)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    storage: Annotated[Storage, Depends(get_storage)],
) -> Data[DocumentDownload]:
    """Return a link that downloads one of the caller's own documents.

    No audit log entry is written: a PA reading their own record is not a staff read of
    private data.
    """
    document = await _find_document_in_scope(
        session, document_id, await _documents_visible_to_caller(session, caller)
    )
    return Data(data=_create_download_link(storage, document))


@states.get('/{document_id}', name="Get a state's document", description=_DETAILS_DESCRIPTION)
async def get_state_document(
    state_code: StateCodeInPath,
    document_id: DocumentId,
    _caller: Annotated[User, require(Permission.READ_PRIVATE, state_param='state_code')],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Data[DocumentOut]:
    """Return the details of a document the state's staff may see; ``documents_visible_to_state`` says which those are."""
    document = await _find_document_in_scope(
        session, document_id, documents_visible_to_state(state_code)
    )
    return Data(data=DocumentOut.model_validate(document))


@states.get(
    '/{document_id}/download',
    name="Download a state's document",
    description=f'{_DOWNLOAD_DESCRIPTION} Every download is recorded in the audit log.',
)
async def download_state_document(
    state_code: StateCodeInPath,
    document_id: DocumentId,
    _caller: Annotated[User, require(Permission.READ_PRIVATE, state_param='state_code')],
    ctx: Annotated[ChangeContext, Depends(get_change_context)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    storage: Annotated[Storage, Depends(get_storage)],
) -> Data[DocumentDownload]:
    """Return a link that downloads a document, and write an audit log entry, because this is a staff read of a private document."""
    document = await _find_document_in_scope(
        session, document_id, documents_visible_to_state(state_code)
    )
    return Data(data=await _create_audited_download_link(session, ctx, storage, document))


@commission.get('/{document_id}', name='Get any document', description=_DETAILS_DESCRIPTION)
async def get_any_document(
    document_id: DocumentId,
    _caller: Annotated[User, require(Permission.COMPACT_ADMIN)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Data[DocumentOut]:
    """Return the details of any document, because the Commission reads every state's records."""
    document = await _find_document_in_scope(
        session, document_id, documents_visible_to_commission()
    )
    return Data(data=DocumentOut.model_validate(document))


@commission.get(
    '/{document_id}/download',
    name='Download any document',
    description=f'{_DOWNLOAD_DESCRIPTION} Every download is recorded in the audit log.',
)
async def download_any_document(
    document_id: DocumentId,
    _caller: Annotated[User, require(Permission.COMPACT_ADMIN)],
    ctx: Annotated[ChangeContext, Depends(get_change_context)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    storage: Annotated[Storage, Depends(get_storage)],
) -> Data[DocumentDownload]:
    """Return a link that downloads a document, and write an audit log entry, because this is a staff read of a private document."""
    document = await _find_document_in_scope(
        session, document_id, documents_visible_to_commission()
    )
    return Data(data=await _create_audited_download_link(session, ctx, storage, document))


async def _create_document_and_upload_form(
    session: AsyncSession,
    ctx: ChangeContext,
    storage: Storage,
    body: DocumentUploadIn,
    *,
    uploaded_in_state: str | None,
) -> DocumentUpload:
    """Save a new ``pending`` document, with its history row and event, and return it with the form that uploads its file.

    ``uploaded_in_state`` is the state whose staff member is uploading, or None for a PA's upload.
    """
    public_id = uuid4()
    document = Document(
        public_id=public_id,
        kind=body.kind,
        file_name=body.file_name,
        content_type=body.content_type,
        size_bytes=body.size_bytes,
        storage_key=build_storage_key(public_id),
        uploaded_in_state=uploaded_in_state,
        created_by=ctx.user_id,
    )
    session.add(document)
    await history.write_history(session, ctx, document, before=None)
    await emit_event(session, ctx, EventType.DOCUMENT_UPLOADED, document)
    await session.commit()
    form = storage.presign_upload(
        document.storage_key,
        content_type=document.content_type,
        size_bytes=document.size_bytes,
        expires=UPLOAD_LINK_LIFETIME,
    )
    return DocumentUpload(
        document=DocumentOut.model_validate(document),
        upload=UploadForm(
            url=form.url, fields=form.fields, expires_at=utc_now() + UPLOAD_LINK_LIFETIME
        ),
    )


async def _documents_visible_to_caller(session: AsyncSession, caller: User) -> ColumnElement[bool]:
    statement = select(col(Practitioner.id)).where(col(Practitioner.user_id) == caller.id)
    practitioner_id = (await session.scalars(statement)).one_or_none()
    return documents_visible_to_practitioner(practitioner_id, caller.id)  # type: ignore[arg-type]  # a loaded user always has an id


async def _find_document_in_scope(
    session: AsyncSession,
    document_id: UUID,
    scope: ColumnElement[bool],
    *,
    lock_document_row: bool = False,
) -> Document:
    """Return the document with this public ID if it matches ``scope``, the condition for the documents the caller may see.

    ``lock_document_row`` keeps any other transaction from changing the document until this
    one ends; a route that changes the document sets it. Raises ``404 NOT_FOUND`` when there
    is no such document or the caller may not see it.
    """
    statement = select(Document).where(col(Document.public_id) == document_id, scope)
    if lock_document_row:
        statement = statement.with_for_update(of=Document)
    document = (await session.scalars(statement)).one_or_none()
    if document is None:
        raise AppError(404, ErrorCode.NotFound, ['No such document'])
    return document


async def _create_audited_download_link(
    session: AsyncSession, ctx: ChangeContext, storage: Storage, document: Document
) -> DocumentDownload:
    link = _create_download_link(storage, document)
    await audit_log.write_audit_entry(session, ctx, 'document.downloaded', document)
    await session.commit()
    return link


def _create_download_link(storage: Storage, document: Document) -> DocumentDownload:
    # The link downloads only the version of the file that was scanned. The upload link can be
    # used more than once, so a newer version that has not been scanned may exist.
    if document.scan_status != ScanStatus.CLEAN:
        raise AppError(
            409,
            ErrorCode.DocumentNotClean,
            [f'The document cannot be downloaded: its malware scan is {document.scan_status}'],
        )
    if not document.scanned_version_id:
        raise AppError(
            409,
            ErrorCode.DocumentNotClean,
            [
                'The document cannot be downloaded: no record says which version of the file was scanned'
            ],
        )
    url = storage.presign_download(
        document.storage_key,
        file_name=document.file_name,
        content_type=document.content_type,
        version_id=document.scanned_version_id,
        expires=DOWNLOAD_LINK_LIFETIME,
    )
    return DocumentDownload(url=url, expires_at=utc_now() + DOWNLOAD_LINK_LIFETIME)
