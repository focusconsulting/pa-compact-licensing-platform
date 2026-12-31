"""Record a state's decision on whether a PA is eligible to join the compact (Rule 3 §3.4(b))."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import TYPE_CHECKING, Any, Literal, get_args

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.days import get_compact_today
from licensing_api.repo.application_review import find_license_on_record
from licensing_api.repo.application_transition import (
    InvalidTransitionError,
    move_application_to_status,
)
from licensing_api.repo.base import utc_now
from licensing_api.repo.credential_lookup import (
    LookupProvider,
    find_latest_lookup,
    pick_licenses_issued_by_state,
)
from licensing_api.repo.document import Document, DocumentOwnerType
from licensing_api.repo.document_owner import attach_document_to_owner
from licensing_api.repo.domain_event import EventType
from licensing_api.repo.history import set_fields_with_history
from licensing_api.repo.license_record import LicenseFields, record_license
from licensing_api.repo.participation_application import (
    ApplicationStatus,
    ParticipationApplication,
    get_application_id,
)
from licensing_api.repo.practitioner import Practitioner
from licensing_api.repo.qualifying_license import (
    LicenseSource,
    LicenseStatus,
    QualifyingLicense,
    normalize_license_number,
)
from licensing_api.repo.reference import RefDenialReason
from licensing_api.repo.state import State

if TYPE_CHECKING:
    # Annotations only: licensing_api.context imports the repo package, so a runtime import would be circular.
    from licensing_api.context import ChangeContext

# The groups of profile fields a state verifies together. Each has its own
# ``<group>_verified_by_state`` and ``<group>_verified_at`` columns on the practitioner.
ProfileFieldGroup = Literal['identity', 'residence', 'contact', 'education', 'certification']
PROFILE_FIELD_GROUPS: tuple[ProfileFieldGroup, ...] = get_args(ProfileFieldGroup)


class LicenseNotOnRecordError(Exception):
    """Raised when a PA is found eligible and neither the state nor FSMB has the license they gave."""


class LicenseLinkedToAnotherPaError(Exception):
    """Raised when the license a PA gave already belongs to another PA."""


@dataclass(frozen=True)
class EligibilityDecision:
    """What staff decided. ``documents`` are the files the state attaches as proof of what it checked."""

    is_eligible: bool
    background_check_completed_on: date
    denial_reason_code: str | None = None
    documents: Sequence[Document] = ()


async def record_eligibility_decision(
    session: AsyncSession,
    ctx: ChangeContext,
    application: ParticipationApplication,
    decision: EligibilityDecision,
) -> None:
    """Record the decision on a submitted application, in the caller's transaction, which the caller commits.

    Eligible links the PA's license to them, marks the license and the PA's profile as
    verified by the state, and makes the state the PA's state of qualifying license
    (Rule 4 §4.3(c)). Either decision stores the day the background check was completed,
    attaches the state's documents, and emits the event that emails the PA and the Commission.

    Raises ``LicenseNotOnRecordError`` or ``LicenseLinkedToAnotherPaError`` when an eligible
    decision has no license to link, and ``InvalidTransitionError`` when the application is
    not submitted. The caller rolls back on any of them.
    """
    _require_application_is_submitted(application)
    now = utc_now()
    fields: dict[str, Any] = {
        'cbc_completed_on': decision.background_check_completed_on,
        'license_verified_at': now,
        'license_verified_by': ctx.user_id,
        'decided_at': now,
        'decided_by': ctx.user_id,
    }
    if decision.is_eligible:
        license = await _link_and_verify_license(session, ctx, application, now)
        await _mark_profile_verified_and_set_state_of_qualifying_license(
            session, ctx, application, now
        )
        fields['qualifying_license_id'] = license.id
        status, event = ApplicationStatus.ELIGIBLE, EventType.APPLICATION_ELIGIBLE
    else:
        fields['denial_reason_code'] = decision.denial_reason_code
        status, event = ApplicationStatus.DENIED, EventType.APPLICATION_DENIED
    await move_application_to_status(session, ctx, application, status, event, **fields)
    for document in decision.documents:
        await attach_document_to_owner(
            session,
            ctx,
            document,
            owner_type=DocumentOwnerType.PARTICIPATION_APPLICATION,
            owner_id=application.id,
        )


def _require_application_is_submitted(application: ParticipationApplication) -> None:
    """Raise ``InvalidTransitionError`` for an application the state cannot decide now.

    This is checked before the license is looked for, so that an application the state no
    longer has is refused for that reason and not for a missing license.
    """
    if application.status != ApplicationStatus.SUBMITTED:
        raise InvalidTransitionError(
            f'An application that is {application.status} cannot be decided'
        )


async def list_eligibility_denial_reasons(session: AsyncSession) -> Sequence[RefDenialReason]:
    """Return the reasons a state may give for finding a PA not eligible, in the order staff choose from.

    "Other" is left out: staff give no words of their own with a decision, so it would tell the PA nothing.
    """
    statement = (
        select(RefDenialReason)
        .where(
            col(RefDenialReason.applies_to) == 'eligibility',
            col(RefDenialReason.is_active),
            col(RefDenialReason.code) != 'eligibility_other',
        )
        .order_by(col(RefDenialReason.sort_order))
    )
    return (await session.scalars(statement)).all()


async def find_fsmb_license_with_claimed_number(
    session: AsyncSession, application: ParticipationApplication
) -> dict[str, Any] | None:
    """Return the license FSMB last reported from the application's state under the number the PA gave, or None.

    None also when FSMB has not been asked, or the PA gave no number. The numbers are compared
    as ``normalize_license_number`` returns them, as they are with the state's record.
    """
    claimed_number = normalize_license_number(application.claimed_license_number)
    lookup = await find_latest_lookup(session, get_application_id(application), LookupProvider.FSMB)
    if lookup is None or not claimed_number:
        return None
    state = await session.get_one(State, application.qualifying_license_state_code)
    for license in pick_licenses_issued_by_state(lookup, state):
        if normalize_license_number(license['license_number']) == claimed_number:
            return license
    return None


async def _link_and_verify_license(
    session: AsyncSession,
    ctx: ChangeContext,
    application: ParticipationApplication,
    verified_at: datetime,
) -> QualifyingLicense:
    """Link the license the PA gave to them and mark it verified by the caller, and return it.

    The state's own record of the license is used when it has one. Otherwise the license
    FSMB reported is written as the state's record: only now, because the state's approval is
    what says the license is the PA's.
    """
    fields, source = await _get_license_to_record(session, application)
    recorded = await record_license(
        session,
        ctx,
        state_code=application.qualifying_license_state_code,
        fields=fields,
        source=source,
        practitioner_id=application.practitioner_id,
    )
    if recorded.link_conflict:
        raise LicenseLinkedToAnotherPaError
    await set_fields_with_history(
        session, ctx, recorded.license, {'verified_by': ctx.user_id, 'verified_at': verified_at}
    )
    return recorded.license


async def _get_license_to_record(
    session: AsyncSession, application: ParticipationApplication
) -> tuple[LicenseFields, LicenseSource]:
    """Return the license to link to the PA, and where it came from. Raises ``LicenseNotOnRecordError`` when neither the state nor FSMB has it."""
    on_record = await find_license_on_record(
        session, application.qualifying_license_state_code, application.claimed_license_number
    )
    if on_record is not None:
        return _copy_license_fields(on_record), LicenseSource(on_record.source)
    reported = await find_fsmb_license_with_claimed_number(session, application)
    if reported is None:
        raise LicenseNotOnRecordError
    # FSMB gives a license's status in the board's own words and does not say whether it is
    # restricted. The state finding the PA eligible is what says the license is active and
    # unrestricted, as of today.
    return LicenseFields(
        license_number=reported['license_number'],
        state_reported_status=LicenseStatus.ACTIVE,
        status_effective_on=await get_compact_today(session),
        issued_on=_parse_iso_date(reported['issue_date']),
        expires_on=_parse_iso_date(reported['expiration_date']),
        is_unrestricted=True,
    ), LicenseSource.FSMB


def _copy_license_fields(license: QualifyingLicense) -> LicenseFields:
    """Return the license's own fields, so that linking it to the PA changes nothing else about it."""
    return LicenseFields(
        license_number=license.license_number,
        state_reported_status=LicenseStatus(license.state_reported_status),
        status_effective_on=license.status_effective_on,
        issued_on=license.issued_on,
        expires_on=license.expires_on,
        is_unrestricted=license.is_unrestricted,
    )


def _parse_iso_date(value: str | None) -> date | None:
    """Return the date in a ``YYYY-MM-DD`` string, or None for a date FSMB did not give."""
    return date.fromisoformat(value) if value else None


async def _mark_profile_verified_and_set_state_of_qualifying_license(
    session: AsyncSession,
    ctx: ChangeContext,
    application: ParticipationApplication,
    verified_at: datetime,
) -> None:
    """Mark each group of the PA's profile fields as verified by the application's state, and make it their state of qualifying license.

    Each group is its own change in the PA's history, so the history shows who verified each one.
    """
    practitioner = await session.get_one(Practitioner, application.practitioner_id)
    state_code = application.qualifying_license_state_code
    for group in PROFILE_FIELD_GROUPS:
        await set_fields_with_history(
            session,
            ctx,
            practitioner,
            {f'{group}_verified_by_state': state_code, f'{group}_verified_at': verified_at},
        )
    await set_fields_with_history(
        session, ctx, practitioner, {'current_qualifying_license_state_code': state_code}
    )
