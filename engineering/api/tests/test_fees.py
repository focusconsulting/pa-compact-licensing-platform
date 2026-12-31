"""The fee in force on a day: the latest row on or before it."""

from datetime import date

import pytest

from licensing_api.repo.fee import Fee, FeeNotSetError, FeeType, get_fee_cents_in_force
from tests.factories import get_system_user_id


async def _add_privilege_fee(session, state_code, amount_cents, effective_from):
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


async def test_the_fee_in_force_returns_the_latest_amount_on_or_before_the_day(db_session):
    await _add_privilege_fee(db_session, 'KS', 5000, date(2026, 1, 1))
    await _add_privilege_fee(db_session, 'KS', 7500, date(2026, 6, 1))

    async def _get_ks_privilege_fee_cents_on(day: date) -> int:
        return await get_fee_cents_in_force(
            db_session, state_code='KS', fee_type=FeeType.PRIVILEGE, on=day
        )

    assert await _get_ks_privilege_fee_cents_on(date(2026, 5, 31)) == 5000
    assert await _get_ks_privilege_fee_cents_on(date(2026, 6, 1)) == 7500
    assert await _get_ks_privilege_fee_cents_on(date(2027, 1, 1)) == 7500


async def test_the_commission_fee_with_no_row_returns_zero(db_session):
    # A state code of None asks for the Commission's fee.
    commission_fee_cents = await get_fee_cents_in_force(
        db_session, state_code=None, fee_type=FeeType.PRIVILEGE, on=date(2026, 12, 7)
    )

    assert commission_fee_cents == 0


async def test_a_state_fee_with_no_row_on_the_day_raises_fee_not_set_error(db_session):
    await _add_privilege_fee(db_session, 'KS', 5000, date(2026, 6, 1))

    with pytest.raises(FeeNotSetError, match='KS has no privilege fee in force on 2026-05-31'):
        await get_fee_cents_in_force(
            db_session, state_code='KS', fee_type=FeeType.PRIVILEGE, on=date(2026, 5, 31)
        )


async def test_the_commission_fee_ignores_a_state_fee_on_the_same_day(db_session):
    await _add_privilege_fee(db_session, 'KS', 5000, date(2026, 1, 1))
    await _add_privilege_fee(db_session, None, 1000, date(2026, 1, 1))

    commission_fee_cents = await get_fee_cents_in_force(
        db_session, state_code=None, fee_type=FeeType.PRIVILEGE, on=date(2026, 12, 7)
    )

    assert commission_fee_cents == 1000
