"""Setting the Commission's fee for a privilege."""

from datetime import date

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.context import ChangeContext
from licensing_api.repo.commission_settings import set_compact_fee
from licensing_api.repo.domain_event import DomainEvent, EventType
from licensing_api.repo.fee import Fee
from tests.factories import make_user

_FEE_SAVED_ON = date(2026, 3, 1)


async def _set_the_compact_fee_to_the_same_amount_twice(db_session: AsyncSession) -> None:
    """Set the Commission's fee to 1,000 cents on ``_FEE_SAVED_ON`` as Commission staff, then set it to the same amount again.

    Two saves of the same amount can both pass the route's comparison before either commits.
    The second, once it has the lock, finds the amount in force and leaves it.
    """
    compact_admin = await make_user(db_session, role='compact_admin')
    ctx = ChangeContext(compact_admin.id, 'req-1')
    await set_compact_fee(db_session, ctx, amount_cents=1000, today=_FEE_SAVED_ON)
    await set_compact_fee(db_session, ctx, amount_cents=1000, today=_FEE_SAVED_ON)


async def test_setting_the_compact_fee_to_the_amount_in_force_adds_no_second_fee(db_session):
    await _set_the_compact_fee_to_the_same_amount_twice(db_session)

    # The Commission's fee is the one that belongs to no state.
    fees = (await db_session.scalars(select(Fee).where(col(Fee.state_code).is_(None)))).all()
    assert [(fee.fee_type, fee.amount_cents, fee.effective_from) for fee in fees] == [
        ('privilege', 1000, _FEE_SAVED_ON)
    ]


async def test_setting_the_compact_fee_to_the_amount_in_force_emits_no_second_event(db_session):
    await _set_the_compact_fee_to_the_same_amount_twice(db_session)

    event_types = await db_session.scalars(
        select(DomainEvent.type).where(col(DomainEvent.type) == EventType.COMPACT_FEE_SET)
    )
    assert list(event_types) == [EventType.COMPACT_FEE_SET]
