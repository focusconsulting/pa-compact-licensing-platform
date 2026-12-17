from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from uuid import UUID, uuid4

from sqlmodel import Field

from licensing_api.repo.base import AuditColumns, TimestampTZ


class TransactionStatus(StrEnum):
    """A payment's states.

    A transaction starts ``initiated`` and becomes ``paid`` or ``expired`` when the
    payment provider says so. A declined card changes nothing: the PA tries again on the
    provider's page, and a checkout nobody completes expires.
    """

    INITIATED = 'initiated'
    PAID = 'paid'
    EXPIRED = 'expired'


class Transaction(AuditColumns, table=True):
    """One payment a PA started for one or more of their privilege requests.

    ``provider_ref`` is the provider's ID for the checkout. ``public_id`` is the reference
    the provider sends back with each event about it.
    """

    # SQLModel defines __tablename__ as a declared_attr method; assigning a string is its documented way to name a table.
    __tablename__ = 'transactions'  # type: ignore[assignment]

    id: int | None = Field(default=None, primary_key=True)
    public_id: UUID = Field(default_factory=uuid4, unique=True)
    practitioner_id: int = Field(foreign_key='practitioners.id')
    status: str = TransactionStatus.INITIATED
    amount_cents: int
    provider_ref: str = Field(unique=True)
    idempotency_key: UUID = Field(default_factory=uuid4, unique=True)
    paid_at: datetime | None = Field(default=None, sa_type=TimestampTZ)
    expired_at: datetime | None = Field(default=None, sa_type=TimestampTZ)


class TransactionLineItem(AuditColumns, table=True):
    """One fee a transaction charged for one privilege request.

    ``state_code`` NULL is the Commission's fee. The amount is the one in force when the
    checkout was created, and a fee of $0 has no line.
    """

    # SQLModel defines __tablename__ as a declared_attr method; assigning a string is its documented way to name a table.
    __tablename__ = 'transaction_line_items'  # type: ignore[assignment]

    id: int | None = Field(default=None, primary_key=True)
    transaction_id: int = Field(foreign_key='transactions.id')
    privilege_request_id: int = Field(foreign_key='privilege_requests.id')
    state_code: str | None = Field(default=None, foreign_key='states.code', max_length=2)
    fee_type: str
    amount_cents: int
