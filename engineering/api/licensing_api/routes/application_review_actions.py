"""Routes for a state's staff to act on an application they are reviewing.

The routes that read the applications are in ``application_review.py``.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any, Literal, Self, cast
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.checkout import expire_open_checkouts_for_practitioner
from licensing_api.consts import StateCodeInPath
from licensing_api.context import ChangeContext, get_change_context
from licensing_api.days import get_compact_today, get_reference_time_zone
from licensing_api.dependencies import get_db_session, get_payment_provider
from licensing_api.errors import AppError, ErrorCode, ErrorResponse
from licensing_api.information_request import is_past_resubmit_by_date
from licensing_api.payments import PaymentProvider, PaymentProviderError
from licensing_api.permissions import Permission, require
from licensing_api.repo.application_transition import (
    InvalidTransitionError,
    check_application_transition,
    move_application_to_status,
)
from licensing_api.repo.base import utc_now
from licensing_api.repo.document import Document, ScanStatus
from licensing_api.repo.domain_event import EventType
from licensing_api.repo.eligibility_decision import (
    EligibilityDecision,
    LicenseLinkedToAnotherPaError,
    LicenseNotOnRecordError,
    list_eligibility_denial_reasons,
    record_eligibility_decision,
)
from licensing_api.repo.eligibility_withdrawal import withdraw_eligibility
from licensing_api.repo.participation_application import (
    ApplicationStatus,
    ParticipationApplication,
)
from licensing_api.repo.user import User
from licensing_api.responses import Data, example
from licensing_api.routes.application_review import (
    EXAMPLE_ROW,
    NOT_FOUND_RESPONSE,
    ApplicationId,
    ApplicationRowOut,
    build_application_rows,
    get_application_in_state_or_404,
)
from licensing_api.routes.qualifying_license import build_linked_to_another_pa_error

states = APIRouter(prefix='/applications')

_WITHDRAWAL_ERRORS: dict[int | str, dict[str, Any]] = {
    **NOT_FOUND_RESPONSE,
    409: {'model': ErrorResponse, 'description': '`INVALID_TRANSITION`'},
}
_ELIGIBILITY_WITHDRAWAL_ERRORS: dict[int | str, dict[str, Any]] = {
    **NOT_FOUND_RESPONSE,
    409: {'model': ErrorResponse, 'description': '`INVALID_TRANSITION` or `CHECKOUT_ALREADY_PAID`'},
    503: {'model': ErrorResponse, 'description': '`PAYMENT_PROVIDER_UNAVAILABLE`'},
}


class InformationRequestCreate(BaseModel):
    """What the state asks the PA to send or explain. The PA reads it on their application."""

    model_config = ConfigDict(
        extra='forbid', json_schema_extra=example(note='Please send your transcript.')
    )

    note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


@states.post(
    '/{application_id}/information-requests',
    status_code=201,
    name='Ask a PA for more information',
    description=(
        'Sends the application back to the PA with a note saying what the state needs '
        '(Rule 3 §3.4(a)(6)). The PA is emailed a link, never the note itself, and answers by '
        'resubmitting. The state may ask as many times as it needs, but only while it has '
        'the application: one that is waiting on the PA, decided, or withdrawn is '
        '`409 INVALID_TRANSITION`.'
    ),
    responses=NOT_FOUND_RESPONSE,
)
async def request_information(
    state_code: StateCodeInPath,
    application_id: ApplicationId,
    body: InformationRequestCreate,
    _caller: Annotated[User, require(Permission.WRITE, state_param='state_code')],
    ctx: Annotated[ChangeContext, Depends(get_change_context)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Data[ApplicationRowOut]:
    """Record the state's request and return the application as the state's list now shows it.

    The response is the list's row, not the whole application, because the caller needs
    ``write`` only and the whole application shows fields that need ``read_private``.
    """
    application = await get_application_in_state_or_404(
        session, state_code, application_id, for_update=True
    )
    try:
        await move_application_to_status(
            session,
            ctx,
            application,
            ApplicationStatus.INFO_REQUESTED,
            EventType.APPLICATION_INFO_REQUESTED,
            request_note=body.note,
        )
    except InvalidTransitionError as error:
        raise AppError(409, ErrorCode.InvalidTransition, [str(error)]) from error
    await session.commit()
    return Data(data=(await build_application_rows(session, [application]))[0])


@states.post(
    '/{application_id}/withdraw',
    name='Withdraw an incomplete application',
    description=(
        'Withdraws an application whose PA did not send what the state asked for within 60 days '
        'of the state receiving it (Rule 3 §3.7(a)(1)). The PA is emailed and may apply again. '
        'Refused with `409 INVALID_TRANSITION` through the last day to answer, and for an '
        'application that is not waiting on the PA.'
    ),
    responses=_WITHDRAWAL_ERRORS,
)
async def withdraw_incomplete_application(
    state_code: StateCodeInPath,
    application_id: ApplicationId,
    _caller: Annotated[User, require(Permission.WRITE, state_param='state_code')],
    ctx: Annotated[ChangeContext, Depends(get_change_context)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Data[ApplicationRowOut]:
    """Withdraw the application and return it as the state's list now shows it."""
    application = await get_application_in_state_or_404(
        session, state_code, application_id, for_update=True
    )
    await _require_application_is_incomplete(session, application)
    await move_application_to_status(
        session,
        ctx,
        application,
        ApplicationStatus.WITHDRAWN,
        EventType.APPLICATION_WITHDRAWN,
        withdrawn_at=utc_now(),
    )
    await session.commit()
    return Data(data=(await build_application_rows(session, [application]))[0])


async def _require_application_is_incomplete(
    session: AsyncSession, application: ParticipationApplication
) -> None:
    """Raise ``409 INVALID_TRANSITION`` unless the application waits on the PA and the last day to answer has ended.

    The status is checked here because a submitted application may also be withdrawn, but only
    by the PA.
    """
    if application.status != ApplicationStatus.INFO_REQUESTED:
        raise AppError(
            409,
            ErrorCode.InvalidTransition,
            [f'An application that is {application.status} is not waiting on the PA'],
        )
    # The database requires a received date on every application that is not a draft.
    opened_at = cast(datetime, application.opened_at)
    today, time_zone = await get_compact_today(session), await get_reference_time_zone(session)
    if not is_past_resubmit_by_date(opened_at, today, time_zone):
        raise AppError(
            409,
            ErrorCode.InvalidTransition,
            ['The PA still has time to send what the state asked for'],
        )


class EligibilityWithdrawalCreate(BaseModel):
    """Why the PA no longer meets the compact's requirements. Only staff of the state that gives it can read it."""

    model_config = ConfigDict(
        extra='forbid',
        json_schema_extra=example(reason='The NCCPA certification lapsed and was not renewed.'),
    )

    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


class EligibilityWithdrawalOut(ApplicationRowOut):
    """The application after the PA's eligibility was withdrawn.

    ``privilege_state_codes`` are the states where the PA held an active privilege, which
    ended with it, in alphabetical order.
    """

    model_config = ConfigDict(
        json_schema_extra=example(
            **{
                **EXAMPLE_ROW,
                'status': ApplicationStatus.ELIGIBILITY_WITHDRAWN,
                'decided_at': '2026-10-20T16:00:00Z',
                'privilege_state_codes': ['OK'],
            }
        )
    )

    privilege_state_codes: list[str]


@states.post(
    '/{application_id}/withdraw-eligibility',
    name="Withdraw a PA's eligibility",
    description=(
        'For a PA the state found eligible who no longer meets the requirements. Every active '
        'privilege the PA holds, in every state, is deactivated with it (Rule 3 §3.9(b)), and each '
        'request awaiting payment or a decision is withdrawn, after any checkout still open for it '
        'is ended. The PA and each of those states are emailed, without the reason. Refused with '
        '`409 INVALID_TRANSITION` for an application that is not `eligible`, '
        '`409 CHECKOUT_ALREADY_PAID` (the PA paid in a checkout whose payment Stripe has not yet '
        'reported), or `503 PAYMENT_PROVIDER_UNAVAILABLE` (Stripe could not be reached to end an '
        'open checkout).'
    ),
    responses=_ELIGIBILITY_WITHDRAWAL_ERRORS,
)
async def withdraw_practitioner_eligibility(
    state_code: StateCodeInPath,
    application_id: ApplicationId,
    body: EligibilityWithdrawalCreate,
    _caller: Annotated[User, require(Permission.WRITE, state_param='state_code')],
    ctx: Annotated[ChangeContext, Depends(get_change_context)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    provider: Annotated[PaymentProvider, Depends(get_payment_provider)],
) -> Data[EligibilityWithdrawalOut]:
    """Withdraw the PA's eligibility, and return the application with the states whose privileges ended."""
    application = await get_application_in_state_or_404(
        session, state_code, application_id, for_update=True
    )
    try:
        # Refuse before Stripe is called, so a refused withdrawal ends no checkout.
        check_application_transition(application, ApplicationStatus.ELIGIBILITY_WITHDRAWN)
        # A checkout left open could still take the PA's money for a request withdrawn here.
        await expire_open_checkouts_for_practitioner(
            session, ctx, provider, application.practitioner_id
        )
        privileges = await withdraw_eligibility(session, ctx, application, body.reason)
    except InvalidTransitionError as error:
        raise AppError(409, ErrorCode.InvalidTransition, [str(error)]) from error
    except PaymentProviderError as error:
        # Nothing was committed. A call Stripe refused as sent would fail again, so it answers 500.
        if not error.retryable:
            raise
        raise AppError(
            503,
            ErrorCode.PaymentProviderUnavailable,
            ["The PA's open payment page could not be closed. Try again in a few minutes."],
        ) from error
    await session.commit()
    row = (await build_application_rows(session, [application]))[0]
    state_codes = sorted(privilege.remote_state_code for privilege in privileges)
    return Data(
        data=EligibilityWithdrawalOut(**row.model_dump(), privilege_state_codes=state_codes)
    )


_DECISION_ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    **NOT_FOUND_RESPONSE,
    409: {
        'model': ErrorResponse,
        'description': (
            '`INVALID_TRANSITION`, `LICENSE_NOT_ON_RECORD`, `LINKED_TO_ANOTHER_PA`, or '
            '`DOCUMENT_NOT_CLEAN`'
        ),
    },
}


class EligibilityDecisionCreate(BaseModel):
    """A state's decision on an application.

    ``checked_license_and_requirements`` is the reviewer's statement that they checked the
    license details and the requirements, and must be true. ``denial_reason_code`` is given
    with ``not_eligible`` and only then. ``document_ids`` are files the reviewer uploaded for
    this state as proof of what they checked.
    """

    model_config = ConfigDict(
        extra='forbid',
        json_schema_extra=example(
            decision='eligible',
            background_check_completed_on=date(2026, 10, 12),
            checked_license_and_requirements=True,
            denial_reason_code=None,
            document_ids=[],
        ),
    )

    decision: Literal['eligible', 'not_eligible']
    background_check_completed_on: date
    checked_license_and_requirements: Literal[True]
    denial_reason_code: str | None = None
    document_ids: list[UUID] = Field(default_factory=list, max_length=20)

    @model_validator(mode='after')
    def _require_a_reason_only_when_not_eligible(self) -> Self:
        """Reject a not-eligible decision with no reason, and an eligible decision with one."""
        if (self.decision == 'not_eligible') != (self.denial_reason_code is not None):
            raise ValueError('denial_reason_code is given with not_eligible, and only then')
        return self


@states.post(
    '/{application_id}/decision',
    name='Record whether a PA is eligible',
    description=(
        "Records the state's decision on a submitted application (Rule 3 §3.4(b)) with the day "
        'the background check was completed, never its results (Rule 4 §4.2(g)). Eligible '
        "links the PA's license to them and marks it and their profile verified. The PA and "
        'the Commission are emailed.\n\n'
        'Refused with `422` for a background check date in the future or a reason that is '
        "not one of the application's `denial_reasons`; `409 INVALID_TRANSITION` unless the "
        'application is submitted; `409 LICENSE_NOT_ON_RECORD` for eligible when neither the '
        'state nor FSMB has a license under the number the PA gave; '
        '`409 LINKED_TO_ANOTHER_PA` when that license belongs to another PA; `404` for a '
        "document that is not the caller's own unattached upload for this state; and "
        '`409 DOCUMENT_NOT_CLEAN` for one whose malware scan is not finished or not clean '
        '(the file names are in `details`). A refused decision saves nothing.'
    ),
    responses=_DECISION_ERROR_RESPONSES,
)
async def record_decision(
    state_code: StateCodeInPath,
    application_id: ApplicationId,
    body: EligibilityDecisionCreate,
    caller: Annotated[User, require(Permission.WRITE, state_param='state_code')],
    ctx: Annotated[ChangeContext, Depends(get_change_context)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Data[ApplicationRowOut]:
    """Record the decision and return the application as the state's list now shows it."""
    application = await get_application_in_state_or_404(
        session, state_code, application_id, for_update=True
    )
    await _require_decision_is_acceptable(session, body)
    decision = EligibilityDecision(
        is_eligible=body.decision == 'eligible',
        background_check_completed_on=body.background_check_completed_on,
        denial_reason_code=body.denial_reason_code,
        documents=await _get_clean_unattached_state_uploads(
            session, caller, state_code, body.document_ids
        ),
    )
    try:
        await record_eligibility_decision(session, ctx, application, decision)
    except (
        InvalidTransitionError,
        LicenseNotOnRecordError,
        LicenseLinkedToAnotherPaError,
    ) as error:
        await session.rollback()
        raise _build_decision_refusal(error) from error
    await session.commit()
    return Data(data=(await build_application_rows(session, [application]))[0])


async def _require_decision_is_acceptable(
    session: AsyncSession, body: EligibilityDecisionCreate
) -> None:
    """Raise ``422`` for a background check completed after today, or a reason staff may not choose."""
    if body.background_check_completed_on > await get_compact_today(session):
        raise AppError(
            422,
            ErrorCode.ValidationError,
            ['body.background_check_completed_on: The date cannot be in the future'],
        )
    reason_codes = {reason.code for reason in await list_eligibility_denial_reasons(session)}
    if body.denial_reason_code is not None and body.denial_reason_code not in reason_codes:
        raise AppError(
            422, ErrorCode.ValidationError, ['body.denial_reason_code: Not a reason to choose from']
        )


async def _get_clean_unattached_state_uploads(
    session: AsyncSession, caller: User, state_code: str, document_ids: list[UUID]
) -> list[Document]:
    """Return the caller's documents with these IDs, which the decision is about to attach.

    Raises ``404 NOT_FOUND`` unless every ID is a document the caller uploaded for this state
    that is not attached to a record yet, and ``409 DOCUMENT_NOT_CLEAN`` when the malware
    scan of any of them has not finished or did not find it clean.
    """
    if not document_ids:
        return []
    statement = select(Document).where(
        col(Document.public_id).in_(document_ids),
        col(Document.created_by) == caller.id,
        col(Document.owner_type).is_(None),
        col(Document.uploaded_in_state) == state_code,
    )
    documents = list((await session.scalars(statement)).all())
    if len(documents) != len(set(document_ids)):
        raise AppError(404, ErrorCode.NotFound, ['No such document'])
    unclean = [
        document.file_name for document in documents if document.scan_status != ScanStatus.CLEAN
    ]
    if unclean:
        raise AppError(409, ErrorCode.DocumentNotClean, unclean)
    return documents


def _build_decision_refusal(error: Exception) -> AppError:
    """Build the ``409`` that tells the caller why the decision was not recorded, from the error the decision raised."""
    if isinstance(error, LicenseNotOnRecordError):
        return AppError(
            409,
            ErrorCode.LicenseNotOnRecord,
            ['Neither the state nor FSMB has a license under the number the PA gave'],
        )
    if isinstance(error, LicenseLinkedToAnotherPaError):
        return build_linked_to_another_pa_error()
    return AppError(409, ErrorCode.InvalidTransition, [str(error)])
