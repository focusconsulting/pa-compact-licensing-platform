from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from sqlalchemy import Column, text
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import Field, col, select

from licensing_api.repo.base import AuditColumns, TimestampTZ, utc_now

if TYPE_CHECKING:
    # Annotations only: licensing_api.context imports the repo package, so a runtime import would be circular.
    from licensing_api.context import ChangeContext


class NotificationStatus(StrEnum):
    """Where a notification is in delivery (``status``); ``sent_at`` is set exactly when it is ``sent``."""

    PENDING = 'pending'
    SENT = 'sent'
    FAILED = 'failed'


class Notification(AuditColumns, table=True):
    """An email waiting to be sent, or already sent. The API only writes the row; the Worker sends the email.

    ``idempotency_key`` is unique, so queueing the same email twice sends it once.
    ``sent_at`` is set exactly when ``status`` is ``sent`` (the ``chk_notifications_sent_at``
    check constraint).
    """

    # SQLModel defines __tablename__ as a declared_attr method; assigning a string is its documented way to name a table.
    __tablename__ = 'notifications'  # type: ignore[assignment]

    id: int | None = Field(default=None, primary_key=True)
    public_id: UUID = Field(default_factory=uuid4, unique=True)
    template: str
    recipient_user_id: int | None = Field(default=None, foreign_key='users.id')
    recipient_email: str
    context: dict[str, Any] = Field(
        default_factory=dict,
        sa_column=Column(JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    )
    idempotency_key: str = Field(unique=True)
    status: str = NotificationStatus.PENDING
    attempts: int = 0
    last_error: str | None = None
    sent_at: datetime | None = Field(default=None, sa_type=TimestampTZ)
    # A failed send is not retried before this time.
    next_attempt_at: datetime = Field(default_factory=utc_now, sa_type=TimestampTZ)


async def queue_notification(
    session: AsyncSession,
    ctx: ChangeContext,
    *,
    template: str,
    recipient_email: str,
    recipient_user_id: int | None = None,
    context: Mapping[str, Any],
    idempotency_key: str,
) -> Notification:
    """Queue one email for the Worker to send, in the caller's transaction, and return its row.

    ``template`` names the email template and ``context`` holds the values it is filled with.
    A repeated ``idempotency_key`` queues nothing and returns the row already queued under
    it, so a handler that runs twice sends once. The address is copied onto the row now: the
    rules send to "the e-mail address currently on-file" (Rule 3 §3.5(b)). Called by event
    handlers, not by routes.
    """
    statement = (
        insert(Notification)
        .values(
            template=template,
            recipient_user_id=recipient_user_id,
            recipient_email=recipient_email,
            context=dict(context),
            idempotency_key=idempotency_key,
            created_by=ctx.user_id,
        )
        .on_conflict_do_nothing(index_elements=['idempotency_key'])
        .returning(Notification)
    )
    queued = (await session.scalars(statement)).one_or_none()
    if queued is not None:
        return queued
    existing = select(Notification).where(col(Notification.idempotency_key) == idempotency_key)
    return (await session.scalars(existing)).one()
