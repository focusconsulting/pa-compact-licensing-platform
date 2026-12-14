from datetime import date

from sqlmodel import col, select

from licensing_api.context import ChangeContext
from licensing_api.repo.commission_settings import set_compact_fee
from licensing_api.repo.domain_event import DomainEvent, EventType
from licensing_api.repo.fee import Fee
from tests.factories import make_user

_FEE_SAVED_ON = date(2026, 3, 1)


async def test_setting_the_compact_fee_to_the_amount_in_force_adds_no_row_or_event(db_session):
    # Two saves of the same amount can both pass the route's comparison before either commits;
    # the second, once it has the lock, finds the amount in force and leaves it.
    user = await make_user(db_session)
    ctx = ChangeContext(user.id, 'req-1')

    await set_compact_fee(db_session, ctx, amount_cents=1000, today=_FEE_SAVED_ON)
    await set_compact_fee(db_session, ctx, amount_cents=1000, today=_FEE_SAVED_ON)

    fees = (await db_session.scalars(select(Fee).where(col(Fee.state_code).is_(None)))).all()
    assert [(fee.fee_type, fee.amount_cents, fee.effective_from) for fee in fees] == [
        ('privilege', 1000, _FEE_SAVED_ON)
    ]
    event_types = await db_session.scalars(
        select(DomainEvent.type).where(col(DomainEvent.type) == EventType.COMPACT_FEE_SET)
    )
    assert list(event_types) == ['compact.fee_set']
