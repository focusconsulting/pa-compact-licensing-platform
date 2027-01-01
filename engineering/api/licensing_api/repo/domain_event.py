from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from sqlalchemy import Column, insert, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import Field, SQLModel

from licensing_api.repo.base import TimestampTZ, get_entity_ref, utc_now

if TYPE_CHECKING:
    # Annotations only: licensing_api.context imports the repo package, so a runtime import would be circular.
    from licensing_api.context import ChangeContext


class EventType(StrEnum):
    """Every type of event the system emits."""

    PRACTITIONER_REGISTERED = 'practitioner.registered'
    PRACTITIONER_PROFILE_CHANGED = 'practitioner.profile_changed'
    PRACTITIONER_EMAIL_CHANGE_REQUESTED = 'practitioner.email_change_requested'
    PRACTITIONER_EMAIL_CHANGED = 'practitioner.email_changed'
    APPLICATION_SUBMITTED = 'application.submitted'
    APPLICATION_INFO_REQUESTED = 'application.info_requested'
    APPLICATION_RESUBMITTED = 'application.resubmitted'
    APPLICATION_ELIGIBLE = 'application.eligible'
    APPLICATION_DENIED = 'application.denied'
    APPLICATION_WITHDRAWN = 'application.withdrawn'
    APPLICATION_ELIGIBILITY_WITHDRAWN = 'application.eligibility_withdrawn'
    PRIVILEGE_SELECTED = 'privilege.selected'
    PRIVILEGE_REQUESTED = 'privilege.requested'
    PRIVILEGE_WITHDRAWN = 'privilege.withdrawn'
    PAYMENT_INITIATED = 'payment.initiated'
    PAYMENT_PAID = 'payment.paid'
    PAYMENT_EXPIRED = 'payment.expired'
    PRIVILEGE_ISSUED = 'privilege.issued'
    PRIVILEGE_DENIED = 'privilege.denied'
    PRIVILEGE_DEACTIVATED = 'privilege.deactivated'
    PRIVILEGE_EXPIRING = 'privilege.expiring'
    PRIVILEGE_EXPIRED = 'privilege.expired'
    QUALIFYING_LICENSE_RECORDED = 'qualifying_license.recorded'
    QUALIFYING_LICENSE_STATUS_CHANGED = 'qualifying_license.status_changed'
    QUALIFYING_LICENSE_RENEWED = 'qualifying_license.renewed'
    ADVERSE_ACTION_REPORTED = 'adverse_action.reported'
    ADVERSE_ACTION_LIFTED = 'adverse_action.lifted'
    SII_FLAGGED = 'sii.flagged'
    SII_CLOSED = 'sii.closed'
    DOCUMENT_UPLOADED = 'document.uploaded'
    DOCUMENT_SCANNED = 'document.scanned'
    DOCUMENT_UPLOAD_CANCELLED = 'document.upload_cancelled'
    STATE_CONFIGURED = 'state.configured'
    STATE_WENT_LIVE = 'state.went_live'
    COMPACT_FEE_SET = 'compact.fee_set'
    USER_INVITED = 'user.invited'
    USER_MFA_RESET = 'user.mfa_reset'


# IDs, codes, and dates only. An event is read by every handler and kept forever, so it never
# carries personal information.
EventPayload = Mapping[str, int | str | UUID | date | None]


class OutsideTransactionError(RuntimeError):
    """Raised when ``emit_event`` is called with no open transaction, because the event could then be saved without the change it describes."""


class DomainEvent(SQLModel, table=True):
    """A record that something changed, such as an application being submitted.

    An event is written in the same transaction as the change it describes, so neither is
    saved without the other. The Worker later runs each handler of the event's type.
    ``payload`` carries IDs, never personal information. ``type`` is one of ``EventType``.
    """

    # SQLModel defines __tablename__ as a declared_attr method; assigning a string is its documented way to name a table.
    __tablename__ = 'domain_events'  # type: ignore[assignment]

    id: int | None = Field(default=None, primary_key=True)
    event_id: UUID = Field(default_factory=uuid4, unique=True)
    type: str
    aggregate_type: str
    # Exactly one: aggregate_id for records with a numeric id, aggregate_key for records keyed by text, such as a state.
    aggregate_id: int | None = None
    aggregate_key: str | None = None
    payload: dict[str, Any] = Field(
        default_factory=dict,
        sa_column=Column(JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    )
    actor_user_id: int | None = Field(default=None, foreign_key='users.id')
    request_id: str | None = None
    occurred_at: datetime = Field(default_factory=utc_now, sa_type=TimestampTZ)
    # When the Worker created this event's delivery rows, one for each handler (ADR-0012).
    dispatched_at: datetime | None = Field(default=None, sa_type=TimestampTZ)


class DomainEventDelivery(SQLModel, table=True):
    """One handler's progress on one event: how many times it was tried, and whether it succeeded.

    A handler can run more than once for the same event, so each handler is written to have
    the same effect however many times it runs.
    """

    # SQLModel defines __tablename__ as a declared_attr method; assigning a string is its documented way to name a table.
    __tablename__ = 'domain_event_deliveries'  # type: ignore[assignment]

    event_id: UUID = Field(primary_key=True, foreign_key='domain_events.event_id')
    # The handler's ``name``, such as 'notifications.send_privilege_issued'. It is not the
    # function's import path, which would change if the function were renamed or moved.
    handler: str = Field(primary_key=True)
    attempts: int = 0
    last_error: str | None = None
    handled_at: datetime | None = Field(default=None, sa_type=TimestampTZ)
    dead_lettered_at: datetime | None = Field(default=None, sa_type=TimestampTZ)
    created_at: datetime = Field(default_factory=utc_now, sa_type=TimestampTZ)
    # A failed delivery is not retried before this time.
    next_attempt_at: datetime = Field(default_factory=utc_now, sa_type=TimestampTZ)


async def emit_event(
    session: AsyncSession,
    ctx: ChangeContext,
    event_type: EventType,
    aggregate: SQLModel,
    payload: EventPayload | None = None,
) -> DomainEvent:
    """Write an event of ``event_type`` about the row ``aggregate``, in the caller's transaction.

    ``aggregate`` is the record that changed, and ``payload`` any extra IDs, codes, or dates
    handlers need. The session is flushed first, so a new ``aggregate`` has its database
    key. The caller commits. Raises ``OutsideTransactionError`` when no transaction is open.
    """
    if not session.in_transaction():
        raise OutsideTransactionError(
            f'{event_type} must be emitted inside the transaction that makes the change'
        )
    await session.flush()
    ref = get_entity_ref(aggregate)
    statement = (
        insert(DomainEvent)
        .values(
            type=event_type,
            aggregate_type=ref.type,
            aggregate_id=ref.id,
            aggregate_key=ref.key,
            payload={key: _to_json_value(value) for key, value in (payload or {}).items()},
            actor_user_id=ctx.user_id,
            request_id=ctx.request_id,
        )
        .returning(DomainEvent)
    )
    return (await session.scalars(statement)).one()


def _to_json_value(value: int | str | UUID | date | None) -> int | str | None:
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, date):
        return value.isoformat()
    return value
