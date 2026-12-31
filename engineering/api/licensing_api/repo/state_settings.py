"""What a state and the Commission configure for a state: its fee, proofs, practice
requirements, email lists, contact for other states, and, from the Commission only, its membership.

Each save is one transaction: the rows, their history, and one event. The caller commits.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING, Any

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import and_, col, select

from licensing_api.repo import history
from licensing_api.repo.base import utc_now
from licensing_api.repo.domain_event import EventType, emit_event
from licensing_api.repo.fee import Fee, FeeType, get_fee_row_in_force
from licensing_api.repo.state import ProofRequirement, State
from licensing_api.repo.state_contact import EMAIL_LIST_PURPOSES, ContactPurpose, StateContact

if TYPE_CHECKING:
    from licensing_api.context import ChangeContext


class SettingsError(ValueError):
    """A change the state's membership or live status does not allow, such as going live twice."""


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
    can_be_qualifying_license_state: bool
    can_be_qualifying_license_state_note: str | None


@dataclass(frozen=True)
class MemberContact:
    """One member state in the list of member contacts; ``contact`` is None until the state adds one."""

    state_code: str
    state_name: str
    contact: AdministratorContact | None


async def read_state_settings(session: AsyncSession, state: State, *, today: date) -> StateSettings:
    """Return the state's settings as of ``today``, with the privilege fee in force that day."""
    fee = await get_fee_row_in_force(
        session, state_code=state.code, fee_type=FeeType.PRIVILEGE, on=today
    )
    contacts = [
        c for c in await _list_all_state_contacts(session, state.code) if c.retired_at is None
    ]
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
        administrator=_build_administrator_from_contact(administrator),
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
    contacts = await _list_all_state_contacts(session, state.code)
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
        values |= _get_membership_column_values_or_raise(state, membership)
    await history.set_fields_with_history(session, ctx, state, values)


async def _save_privilege_fee(
    session: AsyncSession, ctx: ChangeContext, state_code: str, settings: StateSettings, today: date
) -> None:
    """Save the privilege fee from ``today``; None in the settings leaves the fee as it is."""
    if settings.privilege_fee_cents is None:
        return
    await set_fee_from_today(
        session,
        ctx,
        state_code=state_code,
        fee_type=FeeType.PRIVILEGE,
        amount_cents=settings.privilege_fee_cents,
        today=today,
    )


async def set_fee_from_today(
    session: AsyncSession,
    ctx: ChangeContext,
    *,
    state_code: str | None,
    fee_type: FeeType,
    amount_cents: int,
    today: date,
) -> Fee | None:
    """Make ``amount_cents`` the fee ``state_code`` charges for ``fee_type`` from ``today``, with history.

    ``state_code`` None is the Commission's own fee. Returns the row written, or None when
    ``amount_cents`` is already the amount in force.

    A second change on the same day updates that day's row, since the schedule holds one row per
    day; its history keeps the earlier amount. The caller emits the event.
    """
    current = await get_fee_row_in_force(
        session, state_code=state_code, fee_type=fee_type, on=today
    )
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
        MemberContact(state.code, state.name, _build_administrator_from_contact(contact))
        for state, contact in rows
    ]


def _get_membership_column_values_or_raise(state: State, membership: Membership) -> dict[str, Any]:
    """Return the values of the state's membership columns that ``membership`` asks for.

    Raises ``SettingsError`` when ``membership`` would leave a live state not a member, or
    unable to be a state of qualifying license.
    """
    is_member = membership.member_effective_on is not None
    if state.is_live and not is_member:
        raise SettingsError(f'{state.name} is live, so it stays a member')
    if state.is_live and not membership.can_be_qualifying_license_state:
        raise SettingsError(f'{state.name} is live, so it stays a state of qualifying license')
    return {
        'is_member': is_member,
        'member_effective_on': membership.member_effective_on,
        'can_be_qualifying_license_state': membership.can_be_qualifying_license_state,
        # The note says why a state cannot be a state of qualifying license yet, so it goes once it can.
        'can_be_qualifying_license_state_note': None
        if membership.can_be_qualifying_license_state
        else membership.can_be_qualifying_license_state_note,
    }


async def _list_all_state_contacts(session: AsyncSession, state_code: str) -> list[StateContact]:
    """Return every contact the state has had, retired ones included, in the order they were added."""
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
        # The current administrator is retired before the new one is added, because the
        # database allows a state one current administrator.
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
    """Add a current contact for ``purpose`` to the state, with its history row.

    ``name`` and ``phone`` are given for an administrator, and left out for an address on an
    email list.
    """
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


def _build_administrator_from_contact(
    contact: StateContact | None,
) -> AdministratorContact | None:
    """Return the administrator a contact row holds, or None for None: a state that has named no administrator."""
    if contact is None:
        return None
    # An administrator always has a name (chk_state_contacts_administrator_named).
    return AdministratorContact(name=contact.name or '', email=contact.email, phone=contact.phone)
