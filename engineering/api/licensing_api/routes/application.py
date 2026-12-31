"""Routes for a PA's own participation applications: start and save a draft, accept attestations, submit, and withdraw.

A draft is the PA's working copy and writes no history. History starts when the PA's state
of qualifying license receives the application: submit and resubmit each write a history
row that holds the whole application as it was sent.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Path
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.consts import StateCode
from licensing_api.context import ChangeContext, get_change_context
from licensing_api.days import get_reference_time_zone
from licensing_api.dependencies import get_db_session
from licensing_api.errors import AppError, ErrorCode
from licensing_api.information_request import get_latest_information_request, get_resubmit_by_date
from licensing_api.permissions import Permission, require
from licensing_api.practitioners import get_own_practitioner_id
from licensing_api.repo.application_transition import (
    InvalidTransitionError,
    move_application_to_status,
)
from licensing_api.repo.attestation import (
    Attestation,
    AttestationAppliesTo,
    ParticipationApplicationAttestation,
    accept_participation_attestation,
    get_out_of_date_attestation_codes,
)
from licensing_api.repo.base import utc_now
from licensing_api.repo.document import Document, DocumentOwnerType, ScanStatus
from licensing_api.repo.document_owner import attach_document_to_owner
from licensing_api.repo.domain_event import EventType
from licensing_api.repo.history import ParticipationApplicationHistory
from licensing_api.repo.participation_application import (
    OPEN_APPLICATION_STATUSES,
    ApplicationKind,
    ApplicationStatus,
    ParticipationApplication,
    get_application_id,
)
from licensing_api.repo.state import State
from licensing_api.repo.user import User
from licensing_api.responses import Data, example
from licensing_api.routes.document import DocumentOut

me = APIRouter(prefix='/applications')

ApplicationId = Annotated[UUID, Path(description="The application's ID")]

# The statuses in which the PA may change their answers: the ones in which the state of
# qualifying license is not reviewing the application.
_EDITABLE_STATUSES = frozenset({ApplicationStatus.DRAFT, ApplicationStatus.INFO_REQUESTED})
# The kind the client gives the document a PA uploads in reply to a state's request for
# information on their application.
_INFORMATION_RESPONSE_KIND = 'information_response'

_EXAMPLE_ID = UUID('3d7e2a91-6b0c-4f58-a2e4-9c1b8f0d5e36')
_EXAMPLE_ACCEPTED_AT = datetime.fromisoformat('2026-11-12T15:04:05Z')


class AcceptedAttestation(BaseModel):
    """The version of an attestation the PA last accepted on this application."""

    model_config = ConfigDict(
        json_schema_extra=example(code='truthfulness', version=1, accepted_at=_EXAMPLE_ACCEPTED_AT)
    )

    code: str
    version: int
    accepted_at: datetime


class ApplicationOut(BaseModel):
    """A participation application as its PA sees it.

    ``request_note`` is the latest request for information from the state of qualifying license,
    and ``response_note`` the PA's reply.
    While the application waits on information, ``requested_at`` says when that state asked,
    ``resubmit_by`` the last day it must have the answer (Rule 3 §3.7(a)(1)), and ``attestations``
    holds only what the PA accepted since the request reached them. ``response_document`` is the
    document the PA has uploaded to send with their reply, whatever its ``scan_status``, or null
    when they have uploaded none. ``documents`` holds what earlier submissions sent.
    """

    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
        json_schema_extra=example(
            id=_EXAMPLE_ID,
            kind=ApplicationKind.INITIAL,
            status=ApplicationStatus.DRAFT,
            qualifying_license_state_code='KS',
            claimed_license_number='PA-12345',
            claimed_license_expires_on=date(2027, 12, 31),
            opened_at=None,
            request_note=None,
            response_note=None,
            response_document=None,
            requested_at=None,
            resubmit_by=None,
            withdrawn_at=None,
            sworn_at=None,
            attestations=[],
            documents=[],
        ),
    )

    id: UUID = Field(validation_alias='public_id')
    kind: ApplicationKind
    status: ApplicationStatus
    qualifying_license_state_code: str
    claimed_license_number: str | None
    claimed_license_expires_on: date | None
    opened_at: datetime | None
    request_note: str | None
    response_note: str | None
    response_document: DocumentOut | None
    requested_at: datetime | None
    resubmit_by: date | None
    withdrawn_at: datetime | None
    sworn_at: datetime | None
    attestations: list[AcceptedAttestation]
    documents: list[DocumentOut]


class ApplicationCreate(BaseModel):
    """The state the PA designates as their state of qualifying license (Rule 3 §3.4(a)(2))."""

    model_config = ConfigDict(
        extra='forbid', json_schema_extra=example(qualifying_license_state_code='KS')
    )

    qualifying_license_state_code: StateCode


class ApplicationUpdate(BaseModel):
    """The fields a wizard step saves. Omitted fields keep their value.

    ``qualifying_license_state_code`` changes only in a draft, and ``response_note`` only while waiting on information.
    """

    model_config = ConfigDict(
        extra='forbid',
        json_schema_extra=example(
            claimed_license_number='PA-12345', claimed_license_expires_on=date(2027, 12, 31)
        ),
    )

    qualifying_license_state_code: StateCode | None = None
    claimed_license_number: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)] | None
    ) = None
    claimed_license_expires_on: date | None = None
    response_note: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)] | None
    ) = None


class AttestationAccept(BaseModel):
    """The attestation, and the version of its text, the PA accepted."""

    model_config = ConfigDict(
        extra='forbid', json_schema_extra=example(code='truthfulness', version=1)
    )

    code: str
    version: int = Field(ge=1)


class ApplicationSubmit(BaseModel):
    """The sworn statement, and the PA's unattached uploads to send with the application.

    A resubmission takes one document at most: the application's ``response_document``.
    """

    model_config = ConfigDict(
        extra='forbid',
        json_schema_extra=example(sworn=True, sworn_name='Pat Morgan', document_ids=[]),
    )

    sworn: Literal[True]
    sworn_name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
    ]
    document_ids: list[UUID] = Field(default_factory=list, max_length=20)


@me.get(
    '', name='List my applications', description='Your participation applications, newest first.'
)
async def list_my_applications(
    caller: Annotated[User, require(Permission.MANAGE_OWN_RECORD)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Data[list[ApplicationOut]]:
    """Return every application the caller has made, including decided and withdrawn ones."""
    practitioner_id = await get_own_practitioner_id(session, caller)
    statement = (
        select(ParticipationApplication)
        .where(col(ParticipationApplication.practitioner_id) == practitioner_id)
        .order_by(
            col(ParticipationApplication.created_at).desc(), col(ParticipationApplication.id).desc()
        )
    )
    applications = (await session.scalars(statement)).all()
    return Data(data=[await _build_application_response(session, caller, a) for a in applications])


@me.post(
    '',
    status_code=201,
    name='Start my application',
    description=(
        'Starts a draft with the state of qualifying license, which must be live. A PA has one open '
        'application at a time: `409 APPLICATION_OPEN` while another is a draft, submitted, or waiting on '
        'information. An eligible PA gets `409 ALREADY_ELIGIBLE`: changing the state of qualifying license '
        'is not in v1 (Rule 3 §3.6).'
    ),
)
async def start_my_application(
    body: ApplicationCreate,
    caller: Annotated[User, require(Permission.MANAGE_OWN_RECORD)],
    ctx: Annotated[ChangeContext, Depends(get_change_context)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Data[ApplicationOut]:
    """Create a draft application for the caller.

    A draft writes no history and no event, because the state of qualifying license has not
    received it (Rule 3 §3.7(a)).
    """
    practitioner_id = await get_own_practitioner_id(session, caller)
    statuses = {a.status for a in await _get_applications_of_practitioner(session, practitioner_id)}
    if statuses & OPEN_APPLICATION_STATUSES:
        raise AppError(
            409, ErrorCode.ApplicationOpen, ['Continue the application you already started']
        )
    if ApplicationStatus.ELIGIBLE in statuses:
        # Changing the state of qualifying license is not offered: the rules for it are
        # incomplete, and approving a new state ends the PA's privileges (Rule 3 §3.6(d)).
        raise AppError(409, ErrorCode.AlreadyEligible, ['Contact PA Compact to change your state'])
    await _require_state_accepts_applications(session, body.qualifying_license_state_code)
    application = ParticipationApplication(
        practitioner_id=practitioner_id,
        kind=ApplicationKind.INITIAL,
        qualifying_license_state_code=body.qualifying_license_state_code,
        created_by=ctx.user_id,
    )
    session.add(application)
    await session.commit()
    return Data(data=await _build_application_response(session, caller, application))


@me.get('/{application_id}', name='Get my application', description='One of your applications.')
async def get_my_application(
    application_id: ApplicationId,
    caller: Annotated[User, require(Permission.MANAGE_OWN_RECORD)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Data[ApplicationOut]:
    """Return one of the caller's applications. The client reads it to open the application form at the first step left to do."""
    application = await _find_own_application(session, caller, application_id)
    return Data(data=await _build_application_response(session, caller, application))


@me.patch(
    '/{application_id}',
    name='Save my application',
    description=(
        "Saves a wizard step's answers while the application is a draft or waiting on information. "
        '`409 INVALID_TRANSITION` otherwise, when changing the state after submitting, or when replying '
        'to a request the state of qualifying license has not made.'
    ),
)
async def save_my_application(
    application_id: ApplicationId,
    body: ApplicationUpdate,
    caller: Annotated[User, require(Permission.MANAGE_OWN_RECORD)],
    ctx: Annotated[ChangeContext, Depends(get_change_context)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Data[ApplicationOut]:
    """Save changes to the caller's application.

    Saving writes no history: the next submit or resubmit writes the whole application to
    history as it was sent.
    """
    application = await _find_own_application(session, caller, application_id, for_update=True)
    _require_application_is_editable(application)
    changes = body.model_dump(exclude_unset=True)
    if 'qualifying_license_state_code' in changes:
        if application.status != ApplicationStatus.DRAFT:
            raise AppError(
                409,
                ErrorCode.InvalidTransition,
                [
                    'The state cannot change once the state of qualifying license has the '
                    'application'
                ],
            )
        await _require_state_accepts_applications(session, changes['qualifying_license_state_code'])
    if 'response_note' in changes:
        if application.status != ApplicationStatus.INFO_REQUESTED:
            raise AppError(
                409, ErrorCode.InvalidTransition, ['Only a request for information takes a reply']
            )
        changes['response_note'] = changes['response_note'] or None
    for name, value in changes.items():
        setattr(application, name, value)
    application.updated_by = ctx.user_id
    await session.commit()
    return Data(data=await _build_application_response(session, caller, application))


@me.post(
    '/{application_id}/attestations',
    status_code=201,
    name='Accept an attestation',
    description=(
        'Records that you accepted this version of an attestation. `409 ATTESTATIONS_OUT_OF_DATE` when a newer '
        'version exists: read it and accept that one. After a request for information, accept each one '
        'again to resubmit.'
    ),
)
async def accept_attestation(
    application_id: ApplicationId,
    body: AttestationAccept,
    caller: Annotated[User, require(Permission.MANAGE_OWN_RECORD)],
    ctx: Annotated[ChangeContext, Depends(get_change_context)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Data[ApplicationOut]:
    """Record that the caller accepted one version of an attestation on their application.

    Each acceptance is a new row that is never changed. Accepting the same version again adds
    nothing.
    """
    application = await _find_own_application(session, caller, application_id, for_update=True)
    _require_application_is_editable(application)
    attestation = await session.get(Attestation, (body.code, body.version))
    if attestation is None or attestation.applies_to != AttestationAppliesTo.PARTICIPATION:
        raise AppError(404, ErrorCode.NotFound, ['No such attestation'])
    latest = await session.scalar(
        select(Attestation.version)
        .where(col(Attestation.code) == body.code, col(Attestation.retired_at).is_(None))
        .order_by(col(Attestation.version).desc())
        .limit(1)
    )
    if latest != body.version:
        raise AppError(409, ErrorCode.AttestationsOutOfDate, [body.code])
    await accept_participation_attestation(
        session,
        ctx,
        get_application_id(application),
        attestation,
        since=await _get_acceptance_cutoff(session, application),
    )
    await session.commit()
    return Data(data=await _build_application_response(session, caller, application))


@me.post(
    '/{application_id}/submit',
    name='Submit my application',
    description=(
        'Sends a draft to the state of qualifying license, or resubmits one waiting on information, in one '
        'transaction. Refused with `409 INVALID_TRANSITION`, `409 STATE_NOT_LIVE`, or '
        '`409 ATTESTATIONS_OUT_OF_DATE` (the codes to accept are in `details`; a resubmission needs each '
        'accepted since the request), `404` for a document that is not your unattached upload, and '
        '`409 DOCUMENT_NOT_CLEAN` for one whose malware scan is not finished or not clean (the file '
        "names are in `details`). A resubmission takes only the application's `response_document`: "
        '`404` for any other, `409 DOCUMENT_SCAN_NOT_FINISHED` while its malware scan is running, and '
        '`409 DOCUMENT_NOT_CLEAN` once the scan has refused it.'
    ),
)
async def submit_my_application(
    application_id: ApplicationId,
    body: ApplicationSubmit,
    caller: Annotated[User, require(Permission.MANAGE_OWN_RECORD)],
    ctx: Annotated[ChangeContext, Depends(get_change_context)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Data[ApplicationOut]:
    """Send the caller's application to their state of qualifying license, or send it again after a request for information.

    Resubmitting keeps ``opened_at``, because the 60 days the PA has to answer are counted
    from the day the state first received the application (Rule 3 §3.7(a)).
    """
    application = await _find_own_application(session, caller, application_id, for_update=True)
    resubmitting = application.status == ApplicationStatus.INFO_REQUESTED
    if not resubmitting and application.status != ApplicationStatus.DRAFT:
        raise AppError(
            409,
            ErrorCode.InvalidTransition,
            [f'An application that is {application.status} cannot be submitted'],
        )
    await _require_state_accepts_applications(session, application.qualifying_license_state_code)
    request_saved_at = await _get_acceptance_cutoff(session, application)
    stale = await get_out_of_date_attestation_codes(
        session, get_application_id(application), since=request_saved_at
    )
    if stale:
        raise AppError(409, ErrorCode.AttestationsOutOfDate, list(stale))
    documents = await _get_uploads_to_attach(
        session, caller, body.document_ids, request_saved_at=request_saved_at
    )
    now = utc_now()
    fields = {'sworn_name': body.sworn_name, 'sworn_at': now}
    if not resubmitting:
        fields['opened_at'] = now
    event = EventType.APPLICATION_RESUBMITTED if resubmitting else EventType.APPLICATION_SUBMITTED
    await move_application_to_status(
        session, ctx, application, ApplicationStatus.SUBMITTED, event, **fields
    )
    for document in documents:
        await attach_document_to_owner(
            session,
            ctx,
            document,
            owner_type=DocumentOwnerType.PARTICIPATION_APPLICATION,
            owner_id=get_application_id(application),
        )
    await session.commit()
    return Data(data=await _build_application_response(session, caller, application))


@me.post(
    '/{application_id}/withdraw',
    name='Withdraw my application',
    description=(
        'Withdraws an application the state of qualifying license has received and not decided '
        '(Rule 3 §3.7). A draft is never withdrawn: `409 INVALID_TRANSITION`.'
    ),
)
async def withdraw_my_application(
    application_id: ApplicationId,
    caller: Annotated[User, require(Permission.MANAGE_OWN_RECORD)],
    ctx: Annotated[ChangeContext, Depends(get_change_context)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Data[ApplicationOut]:
    """Withdraw the caller's application. To apply again, the PA starts a new application."""
    application = await _find_own_application(session, caller, application_id, for_update=True)
    try:
        await move_application_to_status(
            session,
            ctx,
            application,
            ApplicationStatus.WITHDRAWN,
            EventType.APPLICATION_WITHDRAWN,
            withdrawn_at=utc_now(),
        )
    except InvalidTransitionError as error:
        raise AppError(409, ErrorCode.InvalidTransition, [str(error)]) from error
    await session.commit()
    return Data(data=await _build_application_response(session, caller, application))


async def _get_applications_of_practitioner(
    session: AsyncSession, practitioner_id: int
) -> list[ParticipationApplication]:
    """Return every application the PA has made, drafts included."""
    statement = select(ParticipationApplication).where(
        col(ParticipationApplication.practitioner_id) == practitioner_id
    )
    return list((await session.scalars(statement)).all())


async def _find_own_application(
    session: AsyncSession, caller: User, application_id: UUID, *, for_update: bool = False
) -> ParticipationApplication:
    """Return the caller's application with this public ID. Raises ``404 NOT_FOUND`` when there is none or it belongs to someone else."""
    statement = select(ParticipationApplication).where(
        col(ParticipationApplication.public_id) == application_id,
        col(ParticipationApplication.practitioner_id)
        == await get_own_practitioner_id(session, caller),
    )
    if for_update:
        statement = statement.with_for_update()
    application = (await session.scalars(statement)).one_or_none()
    if application is None:
        raise AppError(404, ErrorCode.NotFound, ['No such application'])
    return application


async def _get_open_information_request(
    session: AsyncSession, application: ParticipationApplication
) -> ParticipationApplicationHistory | None:
    """Return the history row for the state's latest request for information, or None when the application is not waiting on one."""
    if application.status != ApplicationStatus.INFO_REQUESTED:
        return None
    return await get_latest_information_request(session, get_application_id(application))


async def _get_acceptance_cutoff(
    session: AsyncSession, application: ParticipationApplication
) -> datetime | None:
    """Return the time after which the PA must have accepted each attestation for it to count, or None when every acceptance counts.

    While the application waits on information, this is the time the state's latest request
    was saved: the PA accepts each attestation again before resubmitting. It is the time the
    request was saved, not the time it took effect, because a request dated in the past would
    otherwise let earlier acceptances count.
    """
    request = await _get_open_information_request(session, application)
    return request.changed_at if request else None


async def _get_uploads_to_attach(
    session: AsyncSession,
    caller: User,
    document_ids: list[UUID],
    *,
    request_saved_at: datetime | None,
) -> list[Document]:
    """Return the caller's uploads with these IDs, which submit is about to attach to their application.

    ``request_saved_at`` is when the state's request for information was saved, or None when
    the application is a draft. A draft takes any of the caller's clean uploads that are not
    attached. A resubmission takes only the document the caller uploaded in reply to the
    request, so that a file they replaced, or one uploaded for something else, is never sent.
    Raises ``404 NOT_FOUND`` for any other ID, ``409 DOCUMENT_SCAN_NOT_FINISHED`` while the
    reply's malware scan is running, and ``409 DOCUMENT_NOT_CLEAN`` when the scan refused it.
    """
    if request_saved_at is None:
        return await _get_clean_unattached_uploads(session, caller, document_ids)
    if not document_ids:
        return []
    reply = await _get_information_response_upload(session, caller, request_saved_at)
    if reply is None or set(document_ids) != {reply.public_id}:
        raise AppError(404, ErrorCode.NotFound, ['No such document'])
    if reply.scan_status == ScanStatus.PENDING:
        raise AppError(409, ErrorCode.DocumentScanNotFinished, [reply.file_name])
    if reply.scan_status != ScanStatus.CLEAN:
        raise AppError(409, ErrorCode.DocumentNotClean, [reply.file_name])
    return [reply]


def _require_application_is_editable(application: ParticipationApplication) -> None:
    """Raise ``409`` unless the application is one the PA can still change: a draft, or one the state sent back."""
    if application.status not in _EDITABLE_STATUSES:
        raise AppError(
            409,
            ErrorCode.InvalidTransition,
            [f'An application that is {application.status} cannot be changed'],
        )


async def _require_state_accepts_applications(session: AsyncSession, state_code: str) -> None:
    """Raise 409 unless PAs can join the compact with a license from the state: it is live, which a
    state can be only while it is a member and can be a state of qualifying license."""
    state = await session.get(State, state_code)
    if state is None or not (state.is_member and state.is_live):
        raise AppError(409, ErrorCode.StateNotLive, [f'{state_code} is not accepting applications'])


async def _get_clean_unattached_uploads(
    session: AsyncSession, caller: User, document_ids: list[UUID]
) -> list[Document]:
    """Return the caller's documents with these IDs, which the application is about to attach.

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


async def _get_information_response_upload(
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
            col(Document.kind) == _INFORMATION_RESPONSE_KIND,
            col(Document.created_at) > request_saved_at,
            col(Document.owner_type).is_(None),
            col(Document.uploaded_in_state).is_(None),
        )
        .order_by(col(Document.created_at).desc(), col(Document.id).desc())
        .limit(1)
    )
    return (await session.scalars(statement)).one_or_none()


async def _build_application_response(
    session: AsyncSession, caller: User, application: ParticipationApplication
) -> ApplicationOut:
    """Build the response body for one of the caller's applications: its fields, the attestations the PA accepted, and its documents.

    While the application waits on information, only the attestations accepted since the
    state's request are included, and ``response_document`` is the document the caller has
    uploaded in reply.
    """
    request = await _get_open_information_request(session, application)
    response_document = (
        await _get_information_response_upload(session, caller, request.changed_at)
        if request
        else None
    )
    statement = select(ParticipationApplicationAttestation).where(
        col(ParticipationApplicationAttestation.participation_application_id) == application.id
    )
    if request is not None:
        statement = statement.where(
            col(ParticipationApplicationAttestation.accepted_at) > request.changed_at
        )
    accepted = (
        await session.scalars(
            statement.order_by(
                col(ParticipationApplicationAttestation.attestation_code),
                col(ParticipationApplicationAttestation.attestation_version),
                # A resubmission accepts the same version again, and the later acceptance is shown.
                col(ParticipationApplicationAttestation.accepted_at),
            )
        )
    ).all()
    latest = {row.attestation_code: row for row in accepted}
    documents = (
        await session.scalars(
            select(Document)
            .where(
                col(Document.owner_type) == DocumentOwnerType.PARTICIPATION_APPLICATION,
                col(Document.owner_id) == application.id,
                # A document the state attached to its decision is the state's, not the PA's.
                col(Document.uploaded_in_state).is_(None),
            )
            .order_by(col(Document.created_at), col(Document.id))
        )
    ).all()
    waiting = application.status == ApplicationStatus.INFO_REQUESTED
    return ApplicationOut.model_validate(
        {
            **application.model_dump(),
            'response_document': response_document
            and DocumentOut.model_validate(response_document),
            'requested_at': request.took_effect_at if request else None,
            'resubmit_by': get_resubmit_by_date(
                application.opened_at, await get_reference_time_zone(session)
            )
            if waiting and application.opened_at
            else None,
            'attestations': [
                AcceptedAttestation(
                    code=row.attestation_code,
                    version=row.attestation_version,
                    accepted_at=row.accepted_at,
                )
                for row in latest.values()
            ],
            'documents': [DocumentOut.model_validate(d) for d in documents],
        }
    )
