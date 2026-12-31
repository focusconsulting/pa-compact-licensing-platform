"""A PA's requests to change their email address, each confirmed with a code sent to the new address."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import Field, col, select

from licensing_api.repo.base import AuditColumns, TimestampTZ


class EmailChangeRequest(AuditColumns, table=True):
    """One request to change a PA's email. Open until it is confirmed or cancelled.

    ``code_hash`` and ``code_expires_at`` are set when the Worker emails the code. They stay
    empty when the new address already belongs to another account, so no code can confirm the
    request. A request is cancelled when a newer one replaces it or when the PA enters five
    wrong codes.
    """

    # SQLModel defines __tablename__ as a declared_attr method; assigning a string is its documented way to name a table.
    __tablename__ = 'email_change_requests'  # type: ignore[assignment]

    id: int | None = Field(default=None, primary_key=True)
    public_id: UUID = Field(default_factory=uuid4, unique=True)
    user_id: int = Field(foreign_key='users.id')
    new_email: str
    code_hash: str | None = None
    code_expires_at: datetime | None = Field(default=None, sa_type=TimestampTZ)
    failed_attempts: int = 0
    confirmed_at: datetime | None = Field(default=None, sa_type=TimestampTZ)
    cancelled_at: datetime | None = Field(default=None, sa_type=TimestampTZ)

    @property
    def is_open(self) -> bool:
        """Return whether the request can still be confirmed: it is neither confirmed nor cancelled."""
        return self.confirmed_at is None and self.cancelled_at is None


async def lock_open_email_change_request(
    session: AsyncSession, user_id: int
) -> EmailChangeRequest | None:
    """Return the user's open request to change their email, locked until the transaction ends, or None when they have none.

    A user has at most one, because a new request cancels the last.
    """
    statement = (
        select(EmailChangeRequest)
        .where(
            col(EmailChangeRequest.user_id) == user_id,
            col(EmailChangeRequest.confirmed_at).is_(None),
            col(EmailChangeRequest.cancelled_at).is_(None),
        )
        .with_for_update()
    )
    return (await session.scalars(statement)).one_or_none()


async def count_email_change_requests_since(
    session: AsyncSession, user_id: int, since: datetime
) -> int:
    """Return how many requests to change their email the user has made since ``since``, whatever became of them."""
    statement = select(func.count()).where(
        col(EmailChangeRequest.user_id) == user_id, col(EmailChangeRequest.created_at) >= since
    )
    return (await session.scalars(statement)).one()
