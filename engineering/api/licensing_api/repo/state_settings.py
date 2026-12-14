"""What a state and the Commission configure: a state's fee, proofs, practice requirements,
email lists, and contact for other states; membership; going live; and the Commission's fee.

Each save is one transaction: the rows, their history, and one event. The caller commits.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING, Any, cast

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import and_, col, select

from licensing_api.repo import history
from licensing_api.repo.base import utc_now
from licensing_api.repo.domain_event import EventType, emit_event
from licensing_api.repo.fee import Fee, FeeType, fee_cents_in_force, fee_row_in_force
from licensing_api.repo.state import ProofRequirement, State
from licensing_api.repo.state_contact import EMAIL_LIST_PURPOSES, ContactPurpose, StateContact

if TYPE_CHECKING:
    from licensing_api.context import ChangeContext


class SettingsError(ValueError):
    """A change the state's standing in the compact does not allow, such as going live twice."""


@dataclass(frozen=True)
class AdministratorContact:
    """A state's contact for other member states and the Commission."""

    name: str
    email: str
    phone: str | None = None


@dataclass(frozen=True)
class Requirements:
    """What a PA must provide for a privilege in the state, one answer per proof (Rule 3 §3.4(c)(3)-(6))."""

    jurisprudence: ProofRequirement = ProofRequirement.NONE
    supervision_agreement: ProofRequirement = ProofRequirement.NONE
    prescriptive_authority: ProofRequirement = ProofRequirement.NONE
    other_compliance: ProofRequirement = ProofRequirement.NONE


@dataclass(frozen=True)
class StateSettings:
    """What a state's administrator sets. ``privilege_fee_cents`` None leaves the fee as it is."""

    privilege_fee_cents: int | None
    requirements: Requirements
    practice_requirements_url: str | None
    email_lists: Mapping[ContactPurpose, tuple[str, ...]]
    administrator: AdministratorContact | None


@dataclass(frozen=True)
class Membership:
    """What only the Commission sets for a state. No ``member_effective_on`` means not a member."""

    member_effective_on: date | None
    can_be_sql: bool
    can_be_sql_note: str | None


@dataclass(frozen=True)
class MemberContact:
    """One member state's row in the contacts directory; ``contact`` is None until the state adds one."""

    state_code: str
    state_name: str
    contact: AdministratorContact | None


async def read_state_settings(session: AsyncSession, state: State, *, today: date) -> StateSettings:
    """Return the state's settings as of ``today``, with the privilege fee in force that day."""
    fee = await fee_row_in_force(
        session, state_code=state.code, fee_type=FeeType.PRIVILEGE, on=today
    )
    contacts = [c for c in await _state_contacts(session, state.code) if c.retired_at is None]
    administrator = next((c for c in contacts if c.purpose == ContactPurpose.ADMINISTRATOR), None)
    return StateSettings(
        privilege_fee_cents=fee.amount_cents if fee else None,
        requirements=Requirements(
            jurisprudence=ProofRequirement(state.jurisprudence_requirement),
            supervision_agreement=ProofRequirement(state.supervision_agreement_requirement),
            prescriptive_authority=ProofRequirement(state.prescriptive_authority_requirement),
            other_compliance=ProofRequirement(state.other_compliance_requirement),
        ),
        practice_requirements_url=state.practice_requirements_url,
        email_lists={
            purpose: tuple(c.email for c in contacts if c.purpose == purpose)
            for purpose in EMAIL_LIST_PURPOSES
        },
        administrator=_administrator_from_contact(administrator),
    )


async def save_state_settings(
    session: AsyncSession,
    ctx: ChangeContext,
    state: State,
    settings: StateSettings,
    *,
    today: date,
    membership: Membership | None = None,
) -> None:
    """Save ``settings``, and ``membership`` when the Commission gives it, writing history only for
    the rows that change, and emit one ``state.configured`` event.

    The caller saves only settings that differ from those stored, so every save is a change.
    Raises ``SettingsError`` when ``membership`` would leave a live state not a member, or unable
    to be a state of qualifying license.
    """
    await _save_state_columns(session, ctx, state, settings, membership)
    await _save_privilege_fee(session, ctx, state.code, settings, today)
    contacts = await _state_contacts(session, state.code)
    for purpose in EMAIL_LIST_PURPOSES:
        await _replace_email_list(
            session,
            ctx,
            state.code,
            purpose,
            settings.email_lists.get(purpose, ()),
            [contact for contact in contacts if contact.purpose == purpose],
        )
    administrators = [c for c in contacts if c.purpose == ContactPurpose.ADMINISTRATOR]
    await _save_administrator(session, ctx, state.code, settings.administrator, administrators)
    await emit_event(session, ctx, EventType.STATE_CONFIGURED, state)


async def make_live(
    session: AsyncSession, ctx: ChangeContext, state: State, *, today: date
) -> None:
    """Let PAs pick ``state``. One-way.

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
    if not state.can_be_sql:
        raise SettingsError(
            f'{state.name} must be able to be a state of qualifying license before it goes live'
        )
    fee = await fee_row_in_force(
        session, state_code=state.code, fee_type=FeeType.PRIVILEGE, on=today
    )
    if fee is None:
        raise SettingsError(f'{state.name} needs a privilege fee before it goes live')
    await history.set_fields_with_history(session, ctx, state, {'is_live': True})
    await emit_event(session, ctx, EventType.STATE_WENT_LIVE, state)


async def set_compact_fee(
    session: AsyncSession, ctx: ChangeContext, *, amount_cents: int, today: date
) -> bool:
    """Make ``amount_cents`` the Commission's fee per privilege from ``today``. Returns whether it changed."""
    # The Commission's fee has no row of its own to lock, as a state's fee has the state's row,
    # so a lock held until the transaction ends keeps two saves from both adding today's row.
    await session.execute(text("SELECT pg_advisory_xact_lock(hashtext('compact_fee'))"))
    in_force = await fee_cents_in_force(
        session, state_code=None, fee_type=FeeType.PRIVILEGE, on=today
    )
    if in_force == amount_cents:
        return False
    # set_fee returns None only for the amount already in force, which was ruled out above.
    fee = cast(
        Fee,
        await set_fee(
            session,
            ctx,
            state_code=None,
            fee_type=FeeType.PRIVILEGE,
            amount_cents=amount_cents,
            today=today,
        ),
    )
    await emit_event(session, ctx, EventType.COMPACT_FEE_SET, fee)
    return True


async def _save_state_columns(
    session: AsyncSession,
    ctx: ChangeContext,
    state: State,
    settings: StateSettings,
    membership: Membership | None,
) -> None:
    """Save the settings held on the state's own row: its proofs, practice requirements link, and,
    when the Commission gives it, its membership."""
    values: dict[str, Any] = {
        'jurisprudence_requirement': settings.requirements.jurisprudence,
        'supervision_agreement_requirement': settings.requirements.supervision_agreement,
        'prescriptive_authority_requirement': settings.requirements.prescriptive_authority,
        'other_compliance_requirement': settings.requirements.other_compliance,
        'practice_requirements_url': settings.practice_requirements_url,
    }
    if membership is not None:
        values |= _membership_values(state, membership)
    await history.set_fields_with_history(session, ctx, state, values)


async def _save_privilege_fee(
    session: AsyncSession, ctx: ChangeContext, state_code: str, settings: StateSettings, today: date
) -> None:
    """Save the privilege fee from ``today``; None in the settings leaves the fee as it is."""
    if settings.privilege_fee_cents is None:
        return
    await set_fee(
        session,
        ctx,
        state_code=state_code,
        fee_type=FeeType.PRIVILEGE,
        amount_cents=settings.privilege_fee_cents,
        today=today,
    )


async def set_fee(
    session: AsyncSession,
    ctx: ChangeContext,
    *,
    state_code: str | None,
    fee_type: FeeType,
    amount_cents: int,
    today: date,
) -> Fee | None:
    """Make ``amount_cents`` the fee from ``today``, with history. Returns the row written, or None
    when it is already the amount in force.

    A second change on the same day updates that day's row, since the schedule holds one row per
    day; its history keeps the earlier amount. The caller emits the event.
    """
    current = await fee_row_in_force(session, state_code=state_code, fee_type=fee_type, on=today)
    if current is not None and current.amount_cents == amount_cents:
        return None
    if current is not None and current.effective_from == today:
        await history.set_fields_with_history(session, ctx, current, {'amount_cents': amount_cents})
        return current
    row = Fee(
        state_code=state_code,
        fee_type=fee_type,
        amount_cents=amount_cents,
        effective_from=today,
        created_by=ctx.user_id,
    )
    session.add(row)
    await history.write_history(session, ctx, row, before=None)
    return row


async def list_member_contacts(session: AsyncSession) -> list[MemberContact]:
    """Return every member state, by name, with its current administrator contact or None."""
    administrator = and_(
        col(StateContact.state_code) == col(State.code),
        col(StateContact.purpose) == ContactPurpose.ADMINISTRATOR,
        col(StateContact.retired_at).is_(None),
    )
    statement = (
        select(State, StateContact)
        .outerjoin(StateContact, administrator)
        .where(col(State.is_member))
        .order_by(col(State.name))
    )
    rows = (await session.execute(statement)).all()
    return [
        MemberContact(state.code, state.name, _administrator_from_contact(contact))
        for state, contact in rows
    ]


def _membership_values(state: State, membership: Membership) -> dict[str, Any]:
    is_member = membership.member_effective_on is not None
    if state.is_live and not is_member:
        raise SettingsError(f'{state.name} is live, so it stays a member')
    if state.is_live and not membership.can_be_sql:
        raise SettingsError(f'{state.name} is live, so it stays a state of qualifying license')
    return {
        'is_member': is_member,
        'member_effective_on': membership.member_effective_on,
        'can_be_sql': membership.can_be_sql,
        # The note says why a state cannot be a state of qualifying license yet, so it goes once it can.
        'can_be_sql_note': None if membership.can_be_sql else membership.can_be_sql_note,
    }


async def _state_contacts(session: AsyncSession, state_code: str) -> list[StateContact]:
    """Every contact the state has had, retired ones included, in the order they were added."""
    statement = (
        select(StateContact)
        .where(col(StateContact.state_code) == state_code)
        .order_by(col(StateContact.id))
    )
    return list((await session.scalars(statement)).all())


async def _replace_email_list(
    session: AsyncSession,
    ctx: ChangeContext,
    state_code: str,
    purpose: ContactPurpose,
    emails: tuple[str, ...],
    existing: list[StateContact],
) -> None:
    """Make ``emails`` the state's list for ``purpose``: retire the rest, and bring back a retired address.

    ``existing`` is every row the state has had for ``purpose``. Addresses are matched without
    regard to case, so a stored address in capitals is kept, not added again.
    """
    wanted = dict.fromkeys(email.lower() for email in emails)
    for contact in existing:
        retired_at = None if contact.email.lower() in wanted else contact.retired_at or utc_now()
        await history.set_fields_with_history(session, ctx, contact, {'retired_at': retired_at})
    known = {contact.email.lower() for contact in existing}
    for email in wanted:
        if email not in known:
            await _add_state_contact(session, ctx, state_code, purpose, email)


async def _save_administrator(
    session: AsyncSession,
    ctx: ChangeContext,
    state_code: str,
    administrator: AdministratorContact | None,
    rows: list[StateContact],
) -> None:
    """Make ``administrator`` the state's one current contact, reusing a row with the same address,
    matched without regard to case. ``rows`` is every administrator row the state has had."""
    current = next((row for row in rows if row.retired_at is None), None)
    email = administrator.email.lower() if administrator else None
    target = next((row for row in rows if row.email.lower() == email), None)
    if current is not None and current is not target:
        # Retired first: only one administrator may be current, and write_history flushes it.
        await history.set_fields_with_history(session, ctx, current, {'retired_at': utc_now()})
    if administrator is not None:
        await _make_administrator_current(session, ctx, state_code, administrator, target)


async def _make_administrator_current(
    session: AsyncSession,
    ctx: ChangeContext,
    state_code: str,
    administrator: AdministratorContact,
    existing_row: StateContact | None,
) -> None:
    """Add ``administrator`` as a new row, or update and bring back the row with the same address."""
    if existing_row is None:
        await _add_state_contact(
            session,
            ctx,
            state_code,
            ContactPurpose.ADMINISTRATOR,
            administrator.email.lower(),
            name=administrator.name,
            phone=administrator.phone,
        )
        return
    values = {'name': administrator.name, 'phone': administrator.phone, 'retired_at': None}
    await history.set_fields_with_history(session, ctx, existing_row, values)


async def _add_state_contact(
    session: AsyncSession,
    ctx: ChangeContext,
    state_code: str,
    purpose: ContactPurpose,
    email: str,
    *,
    name: str | None = None,
    phone: str | None = None,
) -> None:
    contact = StateContact(
        state_code=state_code,
        purpose=purpose,
        email=email,
        name=name,
        phone=phone,
        created_by=ctx.user_id,
    )
    session.add(contact)
    await history.write_history(session, ctx, contact, before=None)


def _administrator_from_contact(contact: StateContact | None) -> AdministratorContact | None:
    if contact is None:
        return None
    # An administrator always has a name (chk_state_contacts_administrator_named).
    return AdministratorContact(name=contact.name or '', email=contact.email, phone=contact.phone)
