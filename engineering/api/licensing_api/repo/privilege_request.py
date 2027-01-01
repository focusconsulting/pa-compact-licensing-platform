from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from enum import StrEnum
from uuid import UUID, uuid4

from sqlmodel import Field

from licensing_api.repo.base import AuditColumns, TimestampTZ


class PrivilegeRequestStatus(StrEnum):
    """A privilege request's states.

    A request the PA does not complete becomes ``withdrawn``: Rule 3 §3.7(b)(1) says an
    incomplete request is "deemed incomplete and to have been withdrawn". So does a request
    still in progress when the PA stops being eligible.
    """

    PENDING_PAYMENT = 'pending_payment'
    SUBMITTED = 'submitted'
    ISSUED = 'issued'
    DENIED = 'denied'
    WITHDRAWN = 'withdrawn'


OPEN_REQUEST_STATUSES = frozenset(
    {PrivilegeRequestStatus.PENDING_PAYMENT, PrivilegeRequestStatus.SUBMITTED}
)

# A status not listed is final. A PA cannot withdraw a request they have paid for, because fees
# are not refunded. It is withdrawn only when the state that found the PA eligible withdraws
# that eligibility.
PRIVILEGE_REQUEST_TRANSITIONS: Mapping[
    PrivilegeRequestStatus, frozenset[PrivilegeRequestStatus]
] = {
    PrivilegeRequestStatus.PENDING_PAYMENT: frozenset(
        {PrivilegeRequestStatus.SUBMITTED, PrivilegeRequestStatus.WITHDRAWN}
    ),
    PrivilegeRequestStatus.SUBMITTED: frozenset(
        {
            PrivilegeRequestStatus.ISSUED,
            PrivilegeRequestStatus.DENIED,
            PrivilegeRequestStatus.WITHDRAWN,
        }
    ),
}


class PrivilegeRequest(AuditColumns, table=True):
    """A PA's request for a compact privilege in one remote state.

    ``ql_expires_on_snapshot`` is the qualifying license's expiry when the PA
    applied; the privilege, if issued, expires that day whatever happens to the
    license later (Rule 3 §3.5(a)). The database requires it, and ``submitted_at``,
    once the request leaves ``pending_payment``. A practitioner has at most one
    open request per remote state.
    """

    # SQLModel defines __tablename__ as a declared_attr method; assigning a string is its documented way to name a table.
    __tablename__ = 'privilege_requests'  # type: ignore[assignment]

    id: int | None = Field(default=None, primary_key=True)
    public_id: UUID = Field(default_factory=uuid4, unique=True)
    participation_application_id: int = Field(foreign_key='participation_applications.id')
    practitioner_id: int = Field(foreign_key='practitioners.id')
    remote_state_code: str = Field(foreign_key='states.code')
    qualifying_license_id: int = Field(foreign_key='qualifying_licenses.id')
    status: str = PrivilegeRequestStatus.PENDING_PAYMENT
    ql_expires_on_snapshot: date | None = None
    submitted_at: datetime | None = Field(default=None, sa_type=TimestampTZ)
    decided_at: datetime | None = Field(default=None, sa_type=TimestampTZ)
    decided_by: int | None = Field(default=None, foreign_key='users.id')
    denial_reason_code: str | None = Field(default=None, foreign_key='ref_denial_reasons.code')
    denial_reason_detail: str | None = None
    withdrawn_at: datetime | None = Field(default=None, sa_type=TimestampTZ)
    # The name the PA typed to swear the request is true, and when; set when it is created.
    sworn_name: str | None = None
    sworn_at: datetime | None = Field(default=None, sa_type=TimestampTZ)
