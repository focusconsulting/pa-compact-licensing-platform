from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from enum import StrEnum
from typing import cast
from uuid import UUID, uuid4

from sqlmodel import Field

from licensing_api.repo.base import AuditColumns, TimestampTZ


class ApplicationKind(StrEnum):
    """Why a participation application was made: a first application, or a change of state of qualifying license."""

    INITIAL = 'initial'
    # Designating a new state of qualifying license (Rule 3 §3.6(a)).
    CHANGE_QUALIFYING_LICENSE_STATE = 'change_qualifying_license_state'


class ApplicationStatus(StrEnum):
    """The participation application's states."""

    DRAFT = 'draft'
    SUBMITTED = 'submitted'
    INFO_REQUESTED = 'info_requested'
    ELIGIBLE = 'eligible'
    DENIED = 'denied'
    WITHDRAWN = 'withdrawn'
    ELIGIBILITY_WITHDRAWN = 'eligibility_withdrawn'
    # Replaced by a later change_qualifying_license_state application that became eligible (Rule 3 §3.6).
    SUPERSEDED = 'superseded'


OPEN_APPLICATION_STATUSES = frozenset(
    {ApplicationStatus.DRAFT, ApplicationStatus.SUBMITTED, ApplicationStatus.INFO_REQUESTED}
)

# The statuses an application may move to from each status. A status not listed is final.
APPLICATION_TRANSITIONS: Mapping[ApplicationStatus, frozenset[ApplicationStatus]] = {
    ApplicationStatus.DRAFT: frozenset({ApplicationStatus.SUBMITTED}),
    ApplicationStatus.SUBMITTED: frozenset(
        {
            ApplicationStatus.INFO_REQUESTED,
            ApplicationStatus.ELIGIBLE,
            ApplicationStatus.DENIED,
            ApplicationStatus.WITHDRAWN,
        }
    ),
    ApplicationStatus.INFO_REQUESTED: frozenset(
        {ApplicationStatus.SUBMITTED, ApplicationStatus.WITHDRAWN}
    ),
    ApplicationStatus.ELIGIBLE: frozenset(
        {ApplicationStatus.ELIGIBILITY_WITHDRAWN, ApplicationStatus.SUPERSEDED}
    ),
}


class ParticipationApplication(AuditColumns, table=True):
    """A PA's application to participate in the compact.

    The PA's state of qualifying license decides it. The database enforces the
    decision rules: an eligible decision
    needs a linked, verified license and the background check's completion date;
    a denial needs a reason; a practitioner has at most one open application and
    at most one eligible one. ``claimed_license_*`` is what the PA entered, which
    the state of qualifying license compares with the on-file license.
    ``cbc_completed_on`` is a date only, never a result (Rule 4 §4.2).
    """

    # SQLModel defines __tablename__ as a declared_attr method; assigning a string is its documented way to name a table.
    __tablename__ = 'participation_applications'  # type: ignore[assignment]

    id: int | None = Field(default=None, primary_key=True)
    public_id: UUID = Field(default_factory=uuid4, unique=True)
    practitioner_id: int = Field(foreign_key='practitioners.id')
    kind: str = ApplicationKind.INITIAL
    qualifying_license_state_code: str = Field(foreign_key='states.code')
    qualifying_license_id: int | None = Field(default=None, foreign_key='qualifying_licenses.id')
    claimed_license_number: str | None = None
    claimed_license_expires_on: date | None = None
    status: str = ApplicationStatus.DRAFT
    opened_at: datetime | None = Field(default=None, sa_type=TimestampTZ)
    request_note: str | None = None
    # The PA's reply to request_note, sent with the resubmission.
    response_note: str | None = None
    license_verified_at: datetime | None = Field(default=None, sa_type=TimestampTZ)
    license_verified_by: int | None = Field(default=None, foreign_key='users.id')
    cbc_completed_on: date | None = None
    decided_at: datetime | None = Field(default=None, sa_type=TimestampTZ)
    decided_by: int | None = Field(default=None, foreign_key='users.id')
    denial_reason_code: str | None = Field(default=None, foreign_key='ref_denial_reasons.code')
    denial_reason_detail: str | None = None
    withdrawn_at: datetime | None = Field(default=None, sa_type=TimestampTZ)
    eligibility_withdrawn_at: datetime | None = Field(default=None, sa_type=TimestampTZ)
    eligibility_withdrawal_reason: str | None = None
    superseded_at: datetime | None = Field(default=None, sa_type=TimestampTZ)
    # The sworn statement (Rule 3 §3.4(a)(1)), set by submit and by each resubmission.
    sworn_name: str | None = None
    sworn_at: datetime | None = Field(default=None, sa_type=TimestampTZ)


def get_application_id(application: ParticipationApplication) -> int:
    """Return the ID of an application that was read from the database or saved to it.

    ``id`` is typed as optional because a new application has none until it is saved.
    """
    return cast(int, application.id)


def get_received_at(application: ParticipationApplication) -> datetime:
    """Return when the state received an application that is not a draft.

    The database requires a received date (``opened_at``) on every application that is not a
    draft, so call this only for one of those.
    """
    return cast(datetime, application.opened_at)
