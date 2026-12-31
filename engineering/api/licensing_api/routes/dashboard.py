"""The route for the PA's dashboard: their license, applications, privileges, and what they can do next.

Every timeline is read from the history tables, never from events. Every status is either
the one stored on the record or the one the database's status views work out.
"""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import Annotated
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.days import (
    add_days,
    compact_date_at,
    days_between,
    get_compact_today,
    get_reference_time_zone,
)
from licensing_api.dependencies import get_db_session
from licensing_api.information_request import (
    get_request_note_after_history_row,
    get_resubmit_by_date,
)
from licensing_api.permissions import Permission, Role, require
from licensing_api.practitioners import get_own_practitioner_id
from licensing_api.repo.adverse_action import AdverseAction
from licensing_api.repo.history import ParticipationApplicationHistory, PrivilegeHistory
from licensing_api.repo.participation_application import (
    ApplicationKind,
    ApplicationStatus,
    ParticipationApplication,
)
from licensing_api.repo.privilege import AdministratorStatus, Privilege
from licensing_api.repo.privilege_request import (
    PrivilegeRequest,
    PrivilegeRequestStatus,
)
from licensing_api.repo.qualifying_license import QualifyingLicense
from licensing_api.repo.reference import RefDenialReason
from licensing_api.repo.status import (
    CompactEligibility,
    PrivilegeComputedStatus,
    PrivilegeStatus,
    QualifyingLicenseStatus,
)
from licensing_api.repo.user import User
from licensing_api.responses import Data, example

me = APIRouter(prefix='/dashboard')


class ActionKind(StrEnum):
    """The one thing the dashboard offers next."""

    APPLY_FOR_PARTICIPATION = 'apply_for_participation'
    APPLY_FOR_PRIVILEGES = 'apply_for_privileges'


class UnavailableReason(StrEnum):
    """Why the PA cannot apply for privileges yet."""

    APPLICATION_IN_REVIEW = 'application_in_review'
    INFORMATION_REQUESTED = 'information_requested'
    NOT_YET_ELIGIBLE = 'not_yet_eligible'
    # Within two years of a restriction ending (ML §4.A(8)).
    TWO_YEAR_BAR = 'two_year_bar'


class Action(BaseModel):
    """The primary action, and when it is unavailable, every reason why."""

    kind: ActionKind
    available: bool
    reasons: list[UnavailableReason]


class EventKind(StrEnum):
    """What a step was, for the PA to read: worked out from history, never stored."""

    APPLIED = 'applied'
    # The first submit of an application after an earlier one was submitted.
    APPLIED_AGAIN = 'applied_again'
    RESUBMITTED = 'resubmitted'
    INFO_REQUESTED = 'info_requested'
    WITHDRAWN_BY_PA = 'withdrawn_by_pa'
    # Withdrawn by the state's staff. A state may withdraw an incomplete application: one whose
    # request for information went unanswered past its last day (Rule 3 §3.7(a)(1)).
    WITHDRAWN_BY_STATE = 'withdrawn_by_state'
    # Withdrawn by anyone else, such as a system operator.
    WITHDRAWN = 'withdrawn'
    ELIGIBLE = 'eligible'
    DENIED = 'denied'
    ELIGIBILITY_WITHDRAWN = 'eligibility_withdrawn'
    SUPERSEDED = 'superseded'


class ApplicationEvent(BaseModel):
    """One step in an application's history. ``note`` is the state's request when it asked for information."""

    kind: EventKind
    status: ApplicationStatus
    happened_at: datetime
    note: str | None = None


class ApplicationSummary(BaseModel):
    """An application, its decision, and its timeline, oldest first."""

    id: UUID
    kind: ApplicationKind
    status: ApplicationStatus
    qualifying_license_state_code: str
    claimed_license_number: str | None
    opened_at: datetime | None
    decided_at: datetime | None
    withdrawn_at: datetime | None
    denial_reason: str | None
    denial_reason_detail: str | None
    resubmit_by: date | None = Field(
        description=(
            'The last day the state must have the information it asked for: while the request is '
            'open, or after the state withdrew the application because the request went unanswered'
        )
    )
    timeline: list[ApplicationEvent]


class QualifyingLicenseSummary(BaseModel):
    """The license the PA's eligibility rests on, and when its state, ``state_code``, verified it."""

    state_code: str
    license_number: str
    expires_on: date | None
    status: str
    verified_at: datetime | None


class PrivilegeEvent(BaseModel):
    """The day a privilege's status changed, and to what. ``reason`` is the deactivation reason when ``inactive``."""

    status: PrivilegeComputedStatus
    on: date
    reason: str | None = None


class PrivilegeSummary(BaseModel):
    """A privilege as its holder sees it. ``history`` is oldest first."""

    id: UUID
    remote_state_code: str
    privilege_number: str
    status: PrivilegeComputedStatus
    issued_at: datetime
    expires_on: date
    expires_in_days: int | None = Field(
        description="Days from today in the compact's time zone; null once it is inactive or expired"
    )
    history: list[PrivilegeEvent]


class PrivilegeRequestSummary(BaseModel):
    """A request for a privilege the PA has not been issued yet: awaiting payment, or paid and sent to the remote state."""

    id: UUID
    remote_state_code: str
    status: PrivilegeRequestStatus
    submitted_at: datetime | None = Field(
        description='When the request was sent to the state, after payment; null until then'
    )


_EXAMPLE_OPENED_AT = datetime.fromisoformat('2026-10-14T15:00:00Z')
_EXAMPLE_APPLICATION = ApplicationSummary(
    id=UUID('3d7e2a91-6b0c-4f58-a2e4-9c1b8f0d5e36'),
    kind=ApplicationKind.INITIAL,
    status=ApplicationStatus.SUBMITTED,
    qualifying_license_state_code='KS',
    claimed_license_number='PA-000123',
    opened_at=_EXAMPLE_OPENED_AT,
    decided_at=None,
    withdrawn_at=None,
    denial_reason=None,
    denial_reason_detail=None,
    resubmit_by=None,
    timeline=[
        ApplicationEvent(
            kind=EventKind.APPLIED,
            status=ApplicationStatus.SUBMITTED,
            happened_at=_EXAMPLE_OPENED_AT,
        )
    ],
)
_EXAMPLE_ACTION = Action(
    kind=ActionKind.APPLY_FOR_PRIVILEGES,
    available=False,
    reasons=[UnavailableReason.APPLICATION_IN_REVIEW],
)


class Dashboard(BaseModel):
    """Everything the PA's dashboard shows, read from the database on each request."""

    model_config = ConfigDict(
        json_schema_extra=example(
            qualifying_license=None,
            applications=[_EXAMPLE_APPLICATION],
            privileges=[],
            privilege_requests=[],
            primary_action=_EXAMPLE_ACTION,
        )
    )

    qualifying_license: QualifyingLicenseSummary | None
    applications: list[ApplicationSummary] = Field(description='Newest first')
    privileges: list[PrivilegeSummary]
    privilege_requests: list[PrivilegeRequestSummary] = Field(
        description='Requests awaiting payment, and requests the PA paid for whether or not '
        'the state has decided them, in state code order'
    )
    primary_action: Action


@me.get(
    '',
    name='Get my dashboard',
    description='Your license, applications, privileges, and what you can do next.',
)
async def get_my_dashboard(
    caller: Annotated[User, require(Permission.MANAGE_OWN_RECORD)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Data[Dashboard]:
    """Return everything the caller's dashboard shows. Each request reads the PA's records again; nothing is cached."""
    practitioner_id = await get_own_practitioner_id(session, caller)
    applications = list(
        (
            await session.scalars(
                select(ParticipationApplication)
                .where(col(ParticipationApplication.practitioner_id) == practitioner_id)
                .order_by(
                    col(ParticipationApplication.created_at).desc(),
                    col(ParticipationApplication.id).desc(),
                )
            )
        ).all()
    )
    barred = await session.get(CompactEligibility, practitioner_id)
    time_zone = await get_reference_time_zone(session)
    return Data(
        data=Dashboard(
            qualifying_license=await _get_qualifying_license_summary(session, applications),
            applications=[
                await _build_application_summary(
                    session,
                    a,
                    applied_before=_has_applied_before(applications, i),
                    pa_user=caller.id,
                    time_zone=time_zone,
                )
                for i, a in enumerate(applications)
            ],
            privileges=await _get_privilege_summaries(session, practitioner_id),
            privilege_requests=await _get_privilege_requests_to_show(session, practitioner_id),
            primary_action=_decide_primary_action(
                applications, barred is not None and barred.is_barred
            ),
        )
    )


def _has_applied_before(applications: list[ParticipationApplication], index: int) -> bool:
    """Return whether the PA submitted any application before ``applications[index]``.

    ``applications`` is newest first. An application that was never submitted has no ``opened_at``.
    """
    return any(older.opened_at for older in applications[index + 1 :])


def _decide_primary_action(applications: list[ParticipationApplication], barred: bool) -> Action:
    """Decide the one action the dashboard offers next, and whether the PA may take it yet.

    The action is to apply for privileges once the PA is eligible, or has an application that
    could make them eligible. Otherwise it is to apply to participate.

    A pending change of state of qualifying license does not block privileges: the PA stays
    eligible through their current state until the new one decides (Rule 3 §3.6). A barred PA
    cannot be eligible (ML §4.A(8)), so applying to participate waits too.
    """
    statuses = [a.status for a in applications]
    eligible = ApplicationStatus.ELIGIBLE in statuses
    pending = None
    if not eligible:
        if ApplicationStatus.SUBMITTED in statuses:
            pending = UnavailableReason.APPLICATION_IN_REVIEW
        elif ApplicationStatus.INFO_REQUESTED in statuses:
            pending = UnavailableReason.INFORMATION_REQUESTED
        else:
            # Includes a PA whose eligibility a state withdrew: they may apply again straight away.
            reasons = [UnavailableReason.TWO_YEAR_BAR] if barred else []
            return Action(
                kind=ActionKind.APPLY_FOR_PARTICIPATION, available=not reasons, reasons=reasons
            )
    reasons = [] if eligible else [UnavailableReason.NOT_YET_ELIGIBLE, pending]
    if barred:
        reasons.append(UnavailableReason.TWO_YEAR_BAR)
    return Action(kind=ActionKind.APPLY_FOR_PRIVILEGES, available=not reasons, reasons=reasons)


async def _get_qualifying_license_summary(
    session: AsyncSession, applications: list[ParticipationApplication]
) -> QualifyingLicenseSummary | None:
    """Return a summary of the PA's qualifying license, or None when no application is linked to one.

    The license is the one linked to the eligible application, or else to the newest
    application that has one.
    """
    linked = sorted(
        (a for a in applications if a.qualifying_license_id is not None),
        key=lambda a: a.status != ApplicationStatus.ELIGIBLE,
    )
    if not linked:
        return None
    application = linked[0]
    # Exactly one row: a foreign key guarantees the license exists, and the status view has a row
    # for every license.
    license, status = (
        await session.execute(
            select(QualifyingLicense, QualifyingLicenseStatus.status)
            .join(
                QualifyingLicenseStatus,
                col(QualifyingLicenseStatus.qualifying_license_id) == col(QualifyingLicense.id),
            )
            .where(col(QualifyingLicense.id) == application.qualifying_license_id)
        )
    ).one()
    return QualifyingLicenseSummary(
        state_code=license.state_code,
        license_number=license.license_number,
        expires_on=license.expires_on,
        status=status,
        verified_at=application.license_verified_at,
    )


async def _build_application_summary(
    session: AsyncSession,
    application: ParticipationApplication,
    *,
    applied_before: bool,
    pa_user: int,
    time_zone: ZoneInfo,
) -> ApplicationSummary:
    """Build the dashboard's summary of one application, with its timeline read from the application's history.

    ``applied_before`` is whether the PA submitted an earlier application, and ``pa_user`` the
    ID of the PA's user, whose changes are the PA's own.
    """
    rows = (
        await session.scalars(
            select(ParticipationApplicationHistory)
            .where(col(ParticipationApplicationHistory.entity_id) == application.id)
            .order_by(
                col(ParticipationApplicationHistory.changed_at),
                col(ParticipationApplicationHistory.id),
            )
        )
    ).all()
    state_staff = await _get_state_staff_user_ids(session, {row.changed_by for row in rows})
    # A step can carry its own date, such as the day the state reviewed the application. The
    # timeline shows that date rather than when the step was recorded.
    timeline: list[ApplicationEvent] = []
    for row in rows:
        updated = row.updated or {}
        if 'status' not in updated:
            continue
        status = ApplicationStatus(updated['status'])
        timeline.append(
            ApplicationEvent(
                kind=_classify_timeline_event(
                    status,
                    timeline,
                    applied_before,
                    by_pa=row.changed_by == pa_user,
                    by_state=row.changed_by in state_staff,
                ),
                status=status,
                happened_at=row.took_effect_at,
                note=get_request_note_after_history_row(row)
                if status == ApplicationStatus.INFO_REQUESTED
                else None,
            )
        )
    denial = (
        await session.get(RefDenialReason, application.denial_reason_code)
        if application.denial_reason_code
        else None
    )
    return ApplicationSummary(
        id=application.public_id,
        kind=ApplicationKind(application.kind),
        status=ApplicationStatus(application.status),
        qualifying_license_state_code=application.qualifying_license_state_code,
        claimed_license_number=application.claimed_license_number,
        opened_at=application.opened_at,
        decided_at=application.decided_at,
        withdrawn_at=application.withdrawn_at,
        denial_reason=denial.label if denial else None,
        denial_reason_detail=application.denial_reason_detail,
        resubmit_by=get_resubmit_by_date(application.opened_at, time_zone)
        if application.opened_at and _has_open_or_unanswered_request(application, timeline)
        else None,
        timeline=timeline,
    )


async def _get_state_staff_user_ids(session: AsyncSession, user_ids: set[int]) -> set[int]:
    """Return the IDs among ``user_ids`` of users who work for a state: state staff and state admins."""
    statement = select(col(User.id)).where(
        col(User.id).in_(user_ids),
        col(User.role).in_([Role.STATE_STAFF, Role.STATE_ADMIN]),
    )
    return set((await session.scalars(statement)).all())


def _has_open_or_unanswered_request(
    application: ParticipationApplication, timeline: list[ApplicationEvent]
) -> bool:
    """Return whether the state's request for information is open, or the state withdrew the application while it was."""
    if application.status == ApplicationStatus.INFO_REQUESTED:
        return True
    return (
        len(timeline) >= 2
        and timeline[-1].kind == EventKind.WITHDRAWN_BY_STATE
        and timeline[-2].kind == EventKind.INFO_REQUESTED
    )


def _classify_timeline_event(
    status: ApplicationStatus,
    earlier: list[ApplicationEvent],
    applied_before: bool,
    *,
    by_pa: bool,
    by_state: bool,
) -> EventKind:
    """Decide what kind of step a change of status was, for the timeline to show.

    A change to ``submitted`` is the PA's first application, a later application, or a
    resubmission after a request for information. A withdrawal is the PA's own, the state's, or
    someone else's, such as a system operator's. ``earlier`` holds the steps already in this
    application's timeline, ``applied_before`` whether the PA submitted an earlier application,
    ``by_pa`` whether the PA made the change, and ``by_state`` whether the state's staff did.
    """
    if status == ApplicationStatus.SUBMITTED:
        if earlier:
            return EventKind.RESUBMITTED
        return EventKind.APPLIED_AGAIN if applied_before else EventKind.APPLIED
    if status == ApplicationStatus.WITHDRAWN:
        if by_pa:
            return EventKind.WITHDRAWN_BY_PA
        return EventKind.WITHDRAWN_BY_STATE if by_state else EventKind.WITHDRAWN
    return EventKind(status.value)


async def _get_privilege_requests_to_show(
    session: AsyncSession, practitioner_id: int
) -> list[PrivilegeRequestSummary]:
    """Return the practitioner's privilege requests awaiting payment, and those they paid for.

    A paid request stays after its state decides it, so the PA keeps a record of what they paid
    for. An unpaid request that was withdrawn is left out.
    """
    requests = await session.scalars(
        select(PrivilegeRequest)
        .where(
            col(PrivilegeRequest.practitioner_id) == practitioner_id,
            or_(
                col(PrivilegeRequest.status) == PrivilegeRequestStatus.PENDING_PAYMENT,
                col(PrivilegeRequest.submitted_at).is_not(None),
            ),
        )
        .order_by(col(PrivilegeRequest.remote_state_code), col(PrivilegeRequest.id))
    )
    return [
        PrivilegeRequestSummary(
            id=request.public_id,
            remote_state_code=request.remote_state_code,
            status=PrivilegeRequestStatus(request.status),
            submitted_at=request.submitted_at,
        )
        for request in requests
    ]


async def _get_privilege_summaries(
    session: AsyncSession, practitioner_id: int
) -> list[PrivilegeSummary]:
    """Return the dashboard's summary of each of the practitioner's privileges, newest first."""
    today = await get_compact_today(session)
    time_zone = await get_reference_time_zone(session)
    rows = (
        await session.execute(
            select(Privilege, PrivilegeStatus.status)
            .join(PrivilegeStatus, col(PrivilegeStatus.privilege_id) == col(Privilege.id))
            .where(col(Privilege.practitioner_id) == practitioner_id)
            .order_by(col(Privilege.issued_at).desc(), col(Privilege.id).desc())
        )
    ).all()
    summaries = []
    for privilege, status in rows:
        current = PrivilegeComputedStatus(status)
        running = current in (PrivilegeComputedStatus.ACTIVE, PrivilegeComputedStatus.ENCUMBERED)
        summaries.append(
            PrivilegeSummary(
                id=privilege.public_id,
                remote_state_code=privilege.remote_state_code,
                privilege_number=privilege.privilege_number,
                status=current,
                issued_at=privilege.issued_at,
                expires_on=privilege.expires_on,
                expires_in_days=days_between(today, privilege.expires_on) if running else None,
                history=await _build_privilege_history(session, privilege, today, time_zone),
            )
        )
    return summaries


async def _build_privilege_history(
    session: AsyncSession, privilege: Privilege, today: date, time_zone: ZoneInfo
) -> list[PrivilegeEvent]:
    """Return each day the privilege's status changed, and what it changed to, from the day it was issued until today.

    When more than one status could apply on a day, the one shown is chosen in the same order
    as ``v_privilege_status``, the database view that works out a privilege's status today:
    inactive, then expired, then encumbered, then active.

    The status comes from more than the privilege's history rows: an adverse action against
    the privilege encumbers it while the action is in force, and a privilege expires when a
    date passes, which writes no row.
    """
    deactivations: list[tuple[date, str, str | None]] = [
        (
            compact_date_at(row.took_effect_at, time_zone),
            row.updated['administrator_status'],
            row.updated.get('deactivation_reason'),
        )
        for row in (
            await session.scalars(
                select(PrivilegeHistory)
                .where(col(PrivilegeHistory.entity_id) == privilege.id)
                .order_by(col(PrivilegeHistory.changed_at), col(PrivilegeHistory.id))
            )
        ).all()
        if row.updated and 'administrator_status' in row.updated
    ]
    actions = (
        await session.scalars(
            select(AdverseAction).where(col(AdverseAction.privilege_id) == privilege.id)
        )
    ).all()
    issued_on = compact_date_at(privilege.issued_at, time_zone)
    days = {issued_on, add_days(privilege.expires_on, 1)}
    days |= {day for day, _, _ in deactivations}
    for action in actions:
        days.add(action.effective_from)
        if action.effective_until is not None:
            days.add(add_days(action.effective_until, 1))

    events: list[PrivilegeEvent] = []
    for day in sorted(d for d in days if issued_on <= d <= today):
        administrator_status, reason = AdministratorStatus.ACTIVE.value, None
        for changed_on, changed_to, changed_reason in deactivations:
            if changed_on <= day:
                administrator_status, reason = changed_to, changed_reason
        if administrator_status == AdministratorStatus.INACTIVE:
            event = PrivilegeEvent(status=PrivilegeComputedStatus.INACTIVE, on=day, reason=reason)
        elif day > privilege.expires_on:
            event = PrivilegeEvent(status=PrivilegeComputedStatus.EXPIRED, on=day)
        elif any(
            a.effective_from <= day and (a.effective_until is None or day <= a.effective_until)
            for a in actions
        ):
            event = PrivilegeEvent(status=PrivilegeComputedStatus.ENCUMBERED, on=day)
        else:
            event = PrivilegeEvent(status=PrivilegeComputedStatus.ACTIVE, on=day)
        if not events or (events[-1].status, events[-1].reason) != (event.status, event.reason):
            events.append(event)
    return events
