from __future__ import annotations

from datetime import date
from enum import StrEnum
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import Field, col, select

from licensing_api.repo.base import AuditColumns


class FeeType(StrEnum):
    """What a fee is charged for (``fee_type``)."""

    # The fees the state of qualifying license and the Commission charge to apply for
    # participation (Rule 3 §3.4(a)(7)).
    PARTICIPATION = 'participation'
    # The remote state and Commission fees per privilege (Rule 3 §3.4(c)(4)).
    PRIVILEGE = 'privilege'
    RENEWAL = 'renewal'


class Fee(AuditColumns, table=True):
    """One amount in the fee schedule.

    ``state_code`` NULL is the Commission's own fee of that type. Amounts are never
    edited: a new amount is a new row with a later ``effective_from``, and the one
    in force on a day is the latest on or before it.
    """

    # SQLModel defines __tablename__ as a declared_attr method; assigning a string is its documented way to name a table.
    __tablename__ = 'fees'  # type: ignore[assignment]

    id: int | None = Field(default=None, primary_key=True)
    public_id: UUID = Field(default_factory=uuid4, unique=True)
    state_code: str | None = Field(default=None, foreign_key='states.code', max_length=2)
    fee_type: str
    amount_cents: int
    effective_from: date


class FeeNotSetError(Exception):
    """A state has no fee of a type in force on a day. Unlike the Commission's, a state's has no default."""


async def get_fee_row_in_force(
    session: AsyncSession, *, state_code: str | None, fee_type: FeeType, on: date
) -> Fee | None:
    """Return the row of ``state_code``'s fee for ``fee_type`` in force on ``on``, or None when there is none.

    ``state_code`` None is the Commission's own fee. The row in force is the latest that took
    effect on or before ``on``.
    """
    matches_state_code = (
        col(Fee.state_code).is_(None) if state_code is None else col(Fee.state_code) == state_code
    )
    statement = (
        select(Fee)
        .where(matches_state_code, col(Fee.fee_type) == fee_type, col(Fee.effective_from) <= on)
        .order_by(col(Fee.effective_from).desc())
        .limit(1)
    )
    return (await session.scalars(statement)).first()


async def get_fee_cents_in_force(
    session: AsyncSession, *, state_code: str | None, fee_type: FeeType, on: date
) -> int:
    """Return the fee, in cents, that ``state_code`` charges for ``fee_type`` on ``on``.

    ``state_code`` None is the Commission. With no row the Commission's fee is 0, since Rule 6
    has set none, and a state's raises ``FeeNotSetError``.
    """
    row = await get_fee_row_in_force(session, state_code=state_code, fee_type=fee_type, on=on)
    if row is not None:
        return row.amount_cents
    if state_code is None:
        return 0
    raise FeeNotSetError(f'{state_code} has no {fee_type} fee in force on {on}')
