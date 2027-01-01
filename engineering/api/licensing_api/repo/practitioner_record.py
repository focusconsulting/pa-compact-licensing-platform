"""What a state's staff read on a PA's record: the PA's latest application, and what happened to it and to the PA's contact details."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.repo.document import Document, DocumentOwnerType
from licensing_api.repo.domain_event import DomainEvent
from licensing_api.repo.eligibility_decision import ProfileFieldGroup
from licensing_api.repo.history import ParticipationApplicationHistory, PractitionerHistory
from licensing_api.repo.notification import Notification
from licensing_api.repo.participation_application import (
    ApplicationStatus,
    ParticipationApplication,
)
from licensing_api.repo.practitioner import Practitioner, join_name_parts
from licensing_api.repo.scope import practitioner_is_related_to_state
from licensing_api.repo.user import SYSTEM_USER_EMAIL, User, get_state_staff_user_ids


class RecordEventKind(StrEnum):
    """What one row of a PA's history says happened."""

    APPLICATION_SUBMITTED = 'application_submitted'
    INFORMATION_REQUESTED = 'information_requested'
    APPLICATION_RESUBMITTED = 'application_resubmitted'
    REQUIREMENTS_AND_LICENSE_CHECKED = 'requirements_and_license_checked'
    BACKGROUND_CHECK_RECORDED = 'background_check_recorded'
    DECIDED_ELIGIBLE = 'decided_eligible'
    DECIDED_NOT_ELIGIBLE = 'decided_not_eligible'
    APPLICATION_WITHDRAWN = 'application_withdrawn'
    # Withdrawn by the state, which it may do only when the PA did not answer in time.
    APPLICATION_WITHDRAWN_AS_INCOMPLETE = 'application_withdrawn_as_incomplete'
    ELIGIBILITY_WITHDRAWN = 'eligibility_withdrawn'
    EMAIL_SENT = 'email_sent'
    ADDRESS_CHANGED = 'address_changed'
    PHONE_CHANGED = 'phone_changed'
    EMAIL_CHANGED = 'email_changed'


# What each change of an application's status adds to the history, newest first. A decision
# is three rows, because the reviewer records the license and requirements check, the
# background check date, and the decision together.
_RECORD_EVENT_KINDS_BY_NEW_STATUS: dict[str, tuple[RecordEventKind, ...]] = {
    ApplicationStatus.INFO_REQUESTED: (RecordEventKind.INFORMATION_REQUESTED,),
    ApplicationStatus.ELIGIBLE: (
        RecordEventKind.DECIDED_ELIGIBLE,
        RecordEventKind.BACKGROUND_CHECK_RECORDED,
        RecordEventKind.REQUIREMENTS_AND_LICENSE_CHECKED,
    ),
    ApplicationStatus.DENIED: (
        RecordEventKind.DECIDED_NOT_ELIGIBLE,
        RecordEventKind.BACKGROUND_CHECK_RECORDED,
        RecordEventKind.REQUIREMENTS_AND_LICENSE_CHECKED,
    ),
    ApplicationStatus.WITHDRAWN: (RecordEventKind.APPLICATION_WITHDRAWN,),
    ApplicationStatus.ELIGIBILITY_WITHDRAWN: (RecordEventKind.ELIGIBILITY_WITHDRAWN,),
}


# The practitioner fields whose changes the history shows. Under Rule 4 §4.3(e)(1)–(2) the
# Commission keeps the history of a PA's address and email; phone changes are shown with them.
_FIELDS_BY_PROFILE_CHANGE: dict[RecordEventKind, tuple[str, ...]] = {
    RecordEventKind.ADDRESS_CHANGED: (
        'residence_line1',
        'residence_line2',
        'residence_city',
        'residence_region',
        'residence_postal_code',
        'residence_country_code',
    ),
    RecordEventKind.PHONE_CHANGED: ('phone',),
    RecordEventKind.EMAIL_CHANGED: ('correspondence_email',),
}

# The group of fields a state verifies that each change belongs to. The address, phone, and
# email are the only fields a PA can change after a state verifies them.
_GROUP_OF_PROFILE_CHANGE: dict[RecordEventKind, ProfileFieldGroup] = {
    RecordEventKind.ADDRESS_CHANGED: 'residence',
    RecordEventKind.PHONE_CHANGED: 'contact',
    RecordEventKind.EMAIL_CHANGED: 'contact',
}

# The details a PA can change after a state verifies them. A state verifies email and phone as one
# group, so each one keeps its own time of change.
ProfileDetail = Literal['address', 'phone', 'email']

_DETAIL_OF_PROFILE_CHANGE: dict[RecordEventKind, ProfileDetail] = {
    RecordEventKind.ADDRESS_CHANGED: 'address',
    RecordEventKind.PHONE_CHANGED: 'phone',
    RecordEventKind.EMAIL_CHANGED: 'email',
}


@dataclass(frozen=True)
class RecordEvent:
    """One row of a PA's history. ``by_user_id`` is None for an email, which the system sends."""

    happened_at: datetime
    kind: RecordEventKind
    by_user_id: int | None


async def find_practitioner_related_to_state(
    session: AsyncSession, state_code: str, practitioner_public_id: UUID
) -> Practitioner | None:
    """Return the PA with this public ID when the state may see their record, or None.

    A state may see a PA who applied through it, sent it a privilege request, or holds a
    license there.
    """
    statement = select(Practitioner).where(
        col(Practitioner.public_id) == practitioner_public_id,
        practitioner_is_related_to_state(state_code, col(Practitioner.id)),
    )
    return (await session.scalars(statement)).one_or_none()


async def find_latest_application(
    session: AsyncSession, practitioner: Practitioner
) -> ParticipationApplication | None:
    """Return the application the PA sent most recently, or None for a PA who has sent none. A draft is not counted."""
    statement = (
        select(ParticipationApplication)
        .where(
            col(ParticipationApplication.practitioner_id) == practitioner.id,
            col(ParticipationApplication.status) != ApplicationStatus.DRAFT,
        )
        .order_by(col(ParticipationApplication.opened_at).desc())
        .limit(1)
    )
    return (await session.scalars(statement)).one_or_none()


async def list_state_documents(
    session: AsyncSession, application: ParticipationApplication
) -> Sequence[Document]:
    """Return the documents the state of qualifying license attached to its decision on the application, oldest first."""
    statement = (
        select(Document)
        .where(
            col(Document.owner_type) == DocumentOwnerType.PARTICIPATION_APPLICATION,
            col(Document.owner_id) == application.id,
            col(Document.uploaded_in_state) == application.qualifying_license_state_code,
        )
        .order_by(col(Document.created_at), col(Document.id))
    )
    return (await session.scalars(statement)).all()


async def list_record_events(
    session: AsyncSession, practitioner: Practitioner, application: ParticipationApplication | None
) -> list[RecordEvent]:
    """Return the PA's history, newest first.

    It holds each change to the PA's address, phone, and email, and for the application the PA
    sent most recently, each change of its status and each email sent to the PA about it.
    """
    events = await _list_profile_changes(session, practitioner)
    if application is not None:
        events += await _list_status_changes(session, application)
        events += await _list_emails_sent_to_the_pa(session, practitioner, application)
    # The sort keeps rows of the same instant in the order they were built, so the rows of
    # one decision stay in the order ``_RECORD_EVENT_KINDS_BY_NEW_STATUS`` gives them.
    return sorted(events, key=lambda event: event.happened_at, reverse=True)


async def _list_profile_changes(
    session: AsyncSession, practitioner: Practitioner
) -> list[RecordEvent]:
    """Return one event for each change to the PA's address, phone, or email.

    Filling in an empty address or phone is not a change. Setting the correspondence email for
    the first time is, because until then the PA's email was their sign-in email.
    """
    events: list[RecordEvent] = []
    for row in await _list_practitioner_history(session, practitioner):
        # The row that records the practitioner's creation has no earlier values.
        if row.previous is None:
            continue
        previous = row.previous
        changed = _get_fields_changed_in_history_row(row)
        for kind, fields in _FIELDS_BY_PROFILE_CHANGE.items():
            had_a_value = any(previous.get(field) is not None for field in fields)
            if changed.intersection(fields) and (
                had_a_value or kind == RecordEventKind.EMAIL_CHANGED
            ):
                events.append(RecordEvent(row.took_effect_at, kind, row.changed_by))
    return events


async def find_changes_since_verification(
    session: AsyncSession, practitioner: Practitioner
) -> dict[ProfileFieldGroup, dict[ProfileDetail, datetime]]:
    """Return when each of the PA's address, phone, and email last changed after a state verified it, keyed by group.

    A detail is left out when it has not changed since a state last verified its group, and a
    group is left out when none of its details has.
    """
    changed_at: dict[ProfileFieldGroup, dict[ProfileDetail, datetime]] = {}
    for row in await _list_practitioner_history(session, practitioner):
        changed = _get_fields_changed_in_history_row(row)
        for kind, fields in _FIELDS_BY_PROFILE_CHANGE.items():
            group = _GROUP_OF_PROFILE_CHANGE[kind]
            verified_at = getattr(practitioner, f'{group}_verified_at')
            if (
                verified_at is not None
                and row.took_effect_at > verified_at
                and changed.intersection(fields)
            ):
                details = changed_at.setdefault(group, {})
                detail = _DETAIL_OF_PROFILE_CHANGE[kind]
                details[detail] = max(details.get(detail, row.took_effect_at), row.took_effect_at)
    return changed_at


async def _list_practitioner_history(
    session: AsyncSession, practitioner: Practitioner
) -> Sequence[PractitionerHistory]:
    """Return every change to the practitioner, including the row that records its creation."""
    statement = select(PractitionerHistory).where(
        col(PractitionerHistory.entity_id) == practitioner.id
    )
    return (await session.scalars(statement)).all()


def _get_fields_changed_in_history_row(row: PractitionerHistory) -> set[str]:
    """Return the fields one change to the practitioner set or cleared."""
    return {*(row.updated or {}), *(row.removed or {})}


async def _list_status_changes(
    session: AsyncSession, application: ParticipationApplication
) -> list[RecordEvent]:
    """Return the events for each change of the application's status, oldest change first."""
    history = (
        await session.scalars(
            select(ParticipationApplicationHistory)
            .where(col(ParticipationApplicationHistory.entity_id) == application.id)
            .order_by(col(ParticipationApplicationHistory.id))
        )
    ).all()
    state_staff = await get_state_staff_user_ids(session, {row.changed_by for row in history})
    events: list[RecordEvent] = []
    # A submission that follows a request for information is the PA's reply to it.
    answers_a_request = False
    for row in history:
        new_status = (row.updated or {}).get('status')
        kinds = _RECORD_EVENT_KINDS_BY_NEW_STATUS.get(new_status or '', ())
        if new_status == ApplicationStatus.SUBMITTED:
            kinds = (
                RecordEventKind.APPLICATION_RESUBMITTED
                if answers_a_request
                else RecordEventKind.APPLICATION_SUBMITTED,
            )
        if new_status == ApplicationStatus.WITHDRAWN and row.changed_by in state_staff:
            kinds = (RecordEventKind.APPLICATION_WITHDRAWN_AS_INCOMPLETE,)
        answers_a_request = new_status == ApplicationStatus.INFO_REQUESTED
        events += [RecordEvent(row.took_effect_at, kind, row.changed_by) for kind in kinds]
    return events


async def _list_emails_sent_to_the_pa(
    session: AsyncSession, practitioner: Practitioner, application: ParticipationApplication
) -> list[RecordEvent]:
    """Return one event for each email about the application that was sent to the PA.

    An email is tied to the event that caused it by its ``idempotency_key``, which starts with
    the event's ID.
    """
    event_ids = (
        await session.scalars(
            select(col(DomainEvent.event_id)).where(
                col(DomainEvent.aggregate_type) == 'participation_applications',
                col(DomainEvent.aggregate_id) == application.id,
            )
        )
    ).all()
    sent = (
        await session.scalars(
            select(Notification).where(
                col(Notification.recipient_user_id) == practitioner.user_id,
                col(Notification.sent_at).is_not(None),
            )
        )
    ).all()
    about_this_application = {str(event_id) for event_id in event_ids}
    return [
        # ``sent_at`` is set on every row the query returns.
        RecordEvent(email.sent_at, RecordEventKind.EMAIL_SENT, None)  # type: ignore[arg-type]
        for email in sent
        if email.idempotency_key.split(':')[0] in about_this_application
    ]


async def find_users_who_work_for_state(
    session: AsyncSession, user_ids: set[int], state_code: str
) -> set[int]:
    """Return the IDs among ``user_ids`` of the users who work for the state ``state_code``."""
    statement = select(col(User.id)).where(
        col(User.id).in_(user_ids), col(User.state_code) == state_code
    )
    return set((await session.scalars(statement)).all())


async def get_names_of_users(session: AsyncSession, user_ids: set[int]) -> dict[int, str | None]:
    """Return each user's given and family name as one string, or None for the system user, which has no name of its own."""
    users = (await session.scalars(select(User).where(col(User.id).in_(user_ids)))).all()
    return {
        user.id: None
        if user.email == SYSTEM_USER_EMAIL
        else join_name_parts(user.given_name, user.family_name)
        for user in users
    }
