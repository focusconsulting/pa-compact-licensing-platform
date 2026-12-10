"""The fee in force on a day: the latest row on or before it."""

from datetime import date

import pytest

from licensing_api.repo.fee import Fee, FeeNotSetError, FeeType, fee_in_force
from tests.factories import get_system_user_id


async def _fee(session, state_code, amount_cents, effective_from):
    session.add(
        Fee(
            state_code=state_code,
            fee_type=FeeType.PRIVILEGE,
            amount_cents=amount_cents,
            effective_from=effective_from,
            created_by=await get_system_user_id(session),
        )
    )
    await session.flush()


async def test_the_fee_in_force_is_the_latest_on_or_before_the_day(db_session):
    await _fee(db_session, 'KS', 5000, date(2026, 1, 1))
    await _fee(db_session, 'KS', 7500, date(2026, 6, 1))

    async def on(day):
        return await fee_in_force(db_session, state_code='KS', fee_type=FeeType.PRIVILEGE, on=day)

    assert await on(date(2026, 5, 31)) == 5000
    assert await on(date(2026, 6, 1)) == 7500
    assert await on(date(2027, 1, 1)) == 7500


async def test_the_commission_s_fee_is_zero_until_one_is_set(db_session):
    fee = await fee_in_force(
        db_session, state_code=None, fee_type=FeeType.PRIVILEGE, on=date(2026, 12, 7)
    )

    assert fee == 0


async def test_a_state_with_no_fee_in_force_on_the_day_has_none(db_session):
    await _fee(db_session, 'KS', 5000, date(2026, 6, 1))

    with pytest.raises(FeeNotSetError, match='KS has no privilege fee in force on 2026-05-31'):
        await fee_in_force(
            db_session, state_code='KS', fee_type=FeeType.PRIVILEGE, on=date(2026, 5, 31)
        )


async def test_the_commission_s_fee_is_kept_apart_from_each_state_s(db_session):
    await _fee(db_session, 'KS', 5000, date(2026, 1, 1))
    await _fee(db_session, None, 1000, date(2026, 1, 1))

    fee = await fee_in_force(
        db_session, state_code=None, fee_type=FeeType.PRIVILEGE, on=date(2026, 12, 7)
    )

    assert fee == 1000
