"""What only the Commission changes outside a state's settings form: making a state live, and the
Commission's own fee per privilege.

Each change is one transaction: the rows, their history, and one event. The caller commits.
"""

from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from licensing_api.repo import history
from licensing_api.repo.domain_event import EventType, emit_event
from licensing_api.repo.fee import FeeType, get_fee_row_in_force
from licensing_api.repo.state import State
from licensing_api.repo.state_settings import SettingsError, set_fee_from_today

if TYPE_CHECKING:
    from licensing_api.context import ChangeContext


async def make_state_live(
    session: AsyncSession, ctx: ChangeContext, state: State, *, today: date
) -> None:
    """Make a member state live, so PAs can apply through it and request privileges in it, and emit ``state.went_live``.

    A live state cannot be made not live.

    Raises ``SettingsError`` for a state that is already live, is not a member, has a membership
    that starts after ``today``, cannot be a state of qualifying license, or has no privilege fee
    in force today, since a PA could not be charged for a privilege there. A live state must both
    accept applications to join and issue privileges.
    """
    if state.is_live:
        raise SettingsError(f'{state.name} is already live')
    if not state.is_member or state.member_effective_on is None:
        raise SettingsError(f'{state.name} must be a member before it goes live')
    if state.member_effective_on > today:
        raise SettingsError(f'{state.name} cannot go live before its membership starts')
    if not state.can_be_qualifying_license_state:
        raise SettingsError(
            f'{state.name} must be able to be a state of qualifying license before it goes live'
        )
    fee = await get_fee_row_in_force(
        session, state_code=state.code, fee_type=FeeType.PRIVILEGE, on=today
    )
    if fee is None:
        raise SettingsError(f'{state.name} needs a privilege fee before it goes live')
    await history.set_fields_with_history(session, ctx, state, {'is_live': True})
    await emit_event(session, ctx, EventType.STATE_WENT_LIVE, state)


async def set_compact_fee(
    session: AsyncSession, ctx: ChangeContext, *, amount_cents: int, today: date
) -> None:
    """Make ``amount_cents`` the Commission's fee per privilege from ``today``, and emit
    ``compact.fee_set``. The caller saves only an amount that differs from the one in force."""
    # The Commission's fee has no row of its own to lock, as a state's fee has the state's row,
    # so a lock held until the transaction ends keeps two saves from both adding today's row.
    await session.execute(text("SELECT pg_advisory_xact_lock(hashtext('compact_fee'))"))
    fee = await set_fee_from_today(
        session,
        ctx,
        state_code=None,
        fee_type=FeeType.PRIVILEGE,
        amount_cents=amount_cents,
        today=today,
    )
    # None when a save of the same amount committed while this one waited for the lock.
    if fee is not None:
        await emit_event(session, ctx, EventType.COMPACT_FEE_SET, fee)
