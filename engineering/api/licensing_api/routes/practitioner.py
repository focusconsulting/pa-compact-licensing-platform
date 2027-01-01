"""Routes for a state's staff to read the record of a PA their state has a relationship with."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Path
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

from licensing_api.consts import StateCodeInPath
from licensing_api.context import ChangeContext, get_change_context
from licensing_api.dependencies import get_db_session
from licensing_api.errors import AppError, ErrorCode, ErrorResponse
from licensing_api.permissions import Permission, get_held_permissions, require
from licensing_api.repo import audit_log
from licensing_api.repo.participation_application import (
    ApplicationStatus,
    ParticipationApplication,
    get_application_id,
    get_received_at,
)
from licensing_api.repo.practitioner import Practitioner, join_name_parts
from licensing_api.repo.practitioner_record import (
    RecordEvent,
    RecordEventKind,
    find_latest_application,
    find_practitioner_related_to_state,
    find_users_who_work_for_state,
    get_names_of_users,
    list_record_events,
    list_state_documents,
)
from licensing_api.repo.qualifying_license import QualifyingLicense
from licensing_api.repo.reference import RefDenialReason
from licensing_api.repo.state import State
from licensing_api.repo.user import User
from licensing_api.responses import Data, example
from licensing_api.routes.application_review import (
    PERSONAL_INFORMATION_EXAMPLE,
    AcceptedStatementOut,
    PersonalInformationOut,
    build_personal_information,
    get_accepted_statements,
)
from licensing_api.routes.document import DocumentOut

states = APIRouter(prefix='/practitioners')

_PRACTITIONER_NOT_FOUND_RESPONSE: dict[int | str, dict[str, Any]] = {
    404: {'model': ErrorResponse, 'description': 'No such PA with a record in this state'}
}
# The name shown for what the system did, such as sending an email.
_SYSTEM_NAME = 'PA Compact'

_EXAMPLE_RECORD: dict[str, Any] = {
    'id': '5f2c8e1a-7b3d-4c9e-8a1f-2d6b4e9c0a37',
    'name': 'Jordan Sample',
    'state_of_qualifying_license': 'KS',
    'application': {
        'id': '3d7e2a91-6b0c-4f58-a2e4-9c1b8f0d5e36',
        'state_code': 'KS',
        'status': ApplicationStatus.ELIGIBLE,
        'opened_at': '2026-10-14T15:04:05Z',
        'decided_at': '2026-10-20T16:00:00Z',
        'decided_by': 'Taylor Sample',
        'withdrawn_at': None,
        'withdrawn_by_state': False,
        'eligibility_withdrawn_at': None,
        'eligibility_withdrawal_reason': None,
        'may_withdraw_eligibility': True,
        'background_check_completed_on': '2026-10-19',
        'license_number': 'PA-000123',
        'license_expires_on': '2027-06-30',
        'denial_reason': None,
        'statements': [
            {
                'code': 'truthfulness',
                'text': 'I attest that the information in this application is true and accurate.',
                'accepted_at': '2026-10-14T15:04:05Z',
            }
        ],
        'sworn_name': 'Jordan Alex Sample',
        'sworn_at': '2026-10-14T15:04:05Z',
        'documents': [],
    },
    'personal': PERSONAL_INFORMATION_EXAMPLE,
    'history': [
        {
            'happened_at': '2026-11-02T09:30:00Z',
            'kind': 'address_changed',
            'done_by': 'Jordan Sample',
        },
        {
            'happened_at': '2026-10-20T16:00:00Z',
            'kind': 'decided_eligible',
            'done_by': 'Taylor Sample',
        },
        {
            'happened_at': '2026-10-14T15:04:05Z',
            'kind': 'application_submitted',
            'done_by': 'Jordan Sample',
        },
    ],
}


class RecordApplicationOut(BaseModel):
    """The application a PA sent most recently, and the decision on it.

    The decision fields are null until the state decides. ``decided_by`` is the name of the
    staff member who recorded the decision, and is null for every state but the one that
    decided. ``license_number`` and ``license_expires_on`` are the license the state linked to
    the PA when it found them eligible, and ``denial_reason`` the reason it gave for finding
    them not eligible.
    ``documents`` are the files the state attached to its decision, which only that state sees.
    ``withdrawn_at`` is when the application was withdrawn, and ``withdrawn_by_state`` says the
    state withdrew it, because the PA did not send what it asked for in time. Otherwise the PA
    withdrew it themselves.

    ``eligibility_withdrawn_at`` is when the state withdrew the PA's eligibility after finding
    them eligible. Its reason is null for staff of any other state. ``may_withdraw_eligibility``
    says whether the reader may do so now: the PA is eligible through the reader's state, and the
    reader holds ``write`` there.
    """

    id: UUID
    state_code: str
    status: ApplicationStatus
    opened_at: datetime
    decided_at: datetime | None
    decided_by: str | None
    withdrawn_at: datetime | None
    withdrawn_by_state: bool
    eligibility_withdrawn_at: datetime | None
    eligibility_withdrawal_reason: str | None
    may_withdraw_eligibility: bool
    background_check_completed_on: date | None
    license_number: str | None
    license_expires_on: date | None
    denial_reason: str | None
    statements: list[AcceptedStatementOut]
    sworn_name: str | None
    sworn_at: datetime | None
    documents: list[DocumentOut]


class RecordEventOut(BaseModel):
    """One row of a PA's history: when, what happened, and the name of who did it.

    A state reading the history of an application another state decided sees that state's
    staff as, for example, "Kansas staff".
    """

    happened_at: datetime
    kind: RecordEventKind
    done_by: str


class PractitionerRecordOut(BaseModel):
    """A PA's record as a state's staff see it.

    ``state_of_qualifying_license`` is null until a state finds the PA eligible.
    ``application`` is null for a PA who has sent no application. ``history`` is newest first.
    """

    model_config = ConfigDict(json_schema_extra=example(**_EXAMPLE_RECORD))

    id: UUID
    name: str
    state_of_qualifying_license: str | None
    application: RecordApplicationOut | None
    personal: PersonalInformationOut
    history: list[RecordEventOut]


@states.get(
    '/{practitioner_id}',
    name="Get a PA's record",
    description=(
        "A PA's details, the application they sent most recently with the decision on it, "
        'and what has happened to it and to their address, phone, and email. A state reaches '
        'a PA who applied through it, sent it a privilege request, or holds a license there; '
        'any other PA is `404`. Each read is written to the audit log.'
    ),
    responses=_PRACTITIONER_NOT_FOUND_RESPONSE,
)
async def get_practitioner_record(
    state_code: StateCodeInPath,
    practitioner_id: Annotated[UUID, Path(description="The PA's ID")],
    caller: Annotated[User, require(Permission.READ_PRIVATE, state_param='state_code')],
    ctx: Annotated[ChangeContext, Depends(get_change_context)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Data[PractitionerRecordOut]:
    """Return one PA's record, and record that the caller read it."""
    practitioner = await find_practitioner_related_to_state(session, state_code, practitioner_id)
    if practitioner is None:
        raise AppError(404, ErrorCode.NotFound, ['No such PA with a record in this state'])
    await audit_log.write_audit_entry(session, ctx, 'practitioner.read', practitioner)
    await session.commit()
    application = await find_latest_application(session, practitioner)
    events = await list_record_events(session, practitioner, application)
    names = await _get_names_for_history(session, practitioner, application, events)
    if application is not None and application.qualifying_license_state_code != state_code:
        names.update(await _get_state_name_for_staff_of_deciding_state(session, application, names))
    record = PractitionerRecordOut(
        id=practitioner.public_id,
        name=join_name_parts(practitioner.legal_first_name, practitioner.legal_last_name),
        state_of_qualifying_license=practitioner.current_qualifying_license_state_code,
        application=(
            await _build_record_application_response(
                session, application, events, names, state_code, caller
            )
            if application
            else None
        ),
        personal=await build_personal_information(session, practitioner),
        history=[
            RecordEventOut(
                happened_at=event.happened_at, kind=event.kind, done_by=names[event.by_user_id]
            )
            for event in events
        ],
    )
    return Data(data=record)


async def _get_names_for_history(
    session: AsyncSession,
    practitioner: Practitioner,
    application: ParticipationApplication | None,
    events: list[RecordEvent],
) -> dict[int | None, str]:
    """Return the name to show for each user in the history and for whoever decided the application, keyed by user ID.

    The PA is shown by their legal name. The key None is the system, which sends the emails
    and is shown as "PA Compact".
    """
    user_ids = {event.by_user_id for event in events if event.by_user_id is not None}
    if application is not None and application.decided_by is not None:
        user_ids.add(application.decided_by)
    names: dict[int | None, str] = {
        user_id: name or _SYSTEM_NAME
        for user_id, name in (await get_names_of_users(session, user_ids)).items()
    }
    names[None] = _SYSTEM_NAME
    if practitioner.user_id in names:
        names[practitioner.user_id] = join_name_parts(
            practitioner.legal_first_name, practitioner.legal_last_name
        )
    return names


async def _get_state_name_for_staff_of_deciding_state(
    session: AsyncSession, application: ParticipationApplication, names: dict[int | None, str]
) -> dict[int | None, str]:
    """Return what to show in place of the name of each user in ``names`` who works for the state the application was sent to, keyed by user ID.

    Each is shown as the state's name followed by "staff", such as "Kansas staff".
    """
    deciding_state_code = application.qualifying_license_state_code
    user_ids = {user_id for user_id in names if user_id is not None}
    staff_of_deciding_state = await find_users_who_work_for_state(
        session, user_ids, deciding_state_code
    )
    deciding_state = await session.get_one(State, deciding_state_code)
    return dict.fromkeys(staff_of_deciding_state, f'{deciding_state.name} staff')


async def _build_record_application_response(
    session: AsyncSession,
    application: ParticipationApplication,
    events: list[RecordEvent],
    names: dict[int | None, str],
    state_code: str,
    caller: User,
) -> RecordApplicationOut:
    """Build the response for the PA's latest application, as ``state_code`` may see it.

    ``names`` gives the name to show for each user ID, as ``_get_names_for_history`` returns it.
    """
    license_id, reason_code = application.qualifying_license_id, application.denial_reason_code
    license = await session.get_one(QualifyingLicense, license_id) if license_id else None
    reason = await session.get_one(RefDenialReason, reason_code) if reason_code else None
    # Only the state that made the decision sees the documents it attached as proof, the name
    # of the staff member who recorded it, and its reason for withdrawing eligibility.
    is_deciding_state = application.qualifying_license_state_code == state_code
    decider_is_shown = is_deciding_state and application.decided_by is not None
    documents = await list_state_documents(session, application) if is_deciding_state else []
    return RecordApplicationOut(
        id=application.public_id,
        state_code=application.qualifying_license_state_code,
        status=ApplicationStatus(application.status),
        opened_at=get_received_at(application),
        decided_at=application.decided_at,
        decided_by=names[application.decided_by] if decider_is_shown else None,
        withdrawn_at=application.withdrawn_at,
        withdrawn_by_state=any(
            event.kind == RecordEventKind.APPLICATION_WITHDRAWN_AS_INCOMPLETE for event in events
        ),
        eligibility_withdrawn_at=application.eligibility_withdrawn_at,
        eligibility_withdrawal_reason=application.eligibility_withdrawal_reason
        if is_deciding_state
        else None,
        may_withdraw_eligibility=is_deciding_state
        and application.status == ApplicationStatus.ELIGIBLE
        and Permission.WRITE in get_held_permissions(caller, state_code),
        background_check_completed_on=application.cbc_completed_on,
        license_number=license.license_number if license else None,
        license_expires_on=license.expires_on if license else None,
        denial_reason=reason.label if reason else None,
        statements=await get_accepted_statements(session, get_application_id(application)),
        sworn_name=application.sworn_name,
        sworn_at=application.sworn_at,
        documents=[DocumentOut.model_validate(document) for document in documents],
    )
