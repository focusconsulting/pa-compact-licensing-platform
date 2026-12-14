"""State and compact settings: what a state's administrator and the Commission configure, and the
directory of every member state's contact.

A state's administrator works under ``/states/{state_code}``; the Commission reaches the same
settings, and the membership only it sets, under ``/commission``, since a Commission user has no
standing in a state's own routes.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.context import ChangeContext, get_change_context
from licensing_api.days import get_compact_today
from licensing_api.dependencies import get_db_session
from licensing_api.errors import AppError, ErrorCode, ErrorResponse
from licensing_api.permissions import Permission, require
from licensing_api.repo.fee import FeeType, fee_cents_in_force
from licensing_api.repo.state import ProofRequirement, State
from licensing_api.repo.state_contact import ContactPurpose
from licensing_api.repo.state_settings import (
    AdministratorContact,
    Membership,
    Requirements,
    SettingsError,
    StateSettings,
    list_member_contacts,
    make_live,
    read_state_settings,
    save_state_settings,
    set_compact_fee,
)
from licensing_api.repo.user import User
from licensing_api.responses import Data, example

states = APIRouter()
commission = APIRouter()

# The errors the Commission's routes for one state return, so the generated client has their type.
_NOT_FOUND: dict[int | str, dict[str, Any]] = {
    404: {'model': ErrorResponse, 'description': 'No such state'}
}
_REFUSED: dict[int | str, dict[str, Any]] = _NOT_FOUND | {
    409: {'model': ErrorResponse, 'description': "A change the state's standing does not allow"}
}

StateCode = Annotated[str, Path(pattern=r'^[A-Za-z]{2}$', description='Two-letter state code')]
# A plain check, not full address validation: the address is only ever an email recipient.
Email = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, to_lower=True, max_length=254, pattern=r'^[^@\s]+@[^@\s]+\.[^@\s]+$'
    ),
]
EmailList = Annotated[list[Email], Field(max_length=20)]
# A link PAs follow, so only https.
PracticeRequirementsUrl = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=2000, pattern=r'^https://\S+$')
]
FeeCents = Annotated[int, Field(ge=0, le=10_000_000, description='US cents')]


class AdministratorIn(BaseModel):
    """The state's contact for other member states and the Commission."""

    model_config = ConfigDict(extra='forbid')

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    email: Email
    phone: Annotated[str, StringConstraints(strip_whitespace=True, max_length=40)] | None = None


class AdministratorOut(BaseModel):
    """A state's contact for other member states and the Commission."""

    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra=example(
            name='Kai Kansas', email='licensing@ks.example', phone='555-0100'
        ),
    )

    name: str
    email: str
    phone: str | None


class StateSettingsIn(BaseModel):
    """Everything on a state's settings form. Every field is required, so a form sent with a field
    missing is rejected rather than taken to clear it. Saving replaces each email list with the one
    given, and a null ``administrator`` removes the contact; a null ``privilege_fee_cents`` leaves
    the fee as it is, as when the Commission adds a member before the state has set one."""

    model_config = ConfigDict(extra='forbid')

    privilege_fee_cents: FeeCents | None
    jurisprudence_requirement: ProofRequirement
    supervision_agreement_requirement: ProofRequirement
    prescriptive_authority_requirement: ProofRequirement
    other_compliance_requirement: ProofRequirement
    practice_requirements_url: PracticeRequirementsUrl | None
    applications_emails: EmailList
    privileges_emails: EmailList
    discipline_emails: EmailList
    administrator: AdministratorIn | None


class CommissionStateSettingsIn(StateSettingsIn):
    """A state's settings form as the Commission sees it, with what only the Commission sets."""

    member_effective_on: date | None
    can_be_sql: bool
    can_be_sql_note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] | None


class StateStatusOut(BaseModel):
    """A state's standing in the compact, which only the Commission changes."""

    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra=example(
            code='KS',
            name='Kansas',
            is_member=True,
            member_effective_on=date(2026, 1, 1),
            is_live=True,
            can_be_sql=True,
            can_be_sql_note=None,
        ),
    )

    code: str
    name: str
    is_member: bool
    member_effective_on: date | None
    is_live: bool
    can_be_sql: bool
    can_be_sql_note: str | None


_SETTINGS_EXAMPLE = {
    'status': StateStatusOut.model_json_schema()['examples'][0],
    'privilege_fee_cents': 10000,
    'jurisprudence_requirement': ProofRequirement.ATTESTATION,
    'supervision_agreement_requirement': ProofRequirement.NONE,
    'prescriptive_authority_requirement': ProofRequirement.NONE,
    'other_compliance_requirement': ProofRequirement.NONE,
    'practice_requirements_url': 'https://ks.example/pa-practice',
    'applications_emails': ['licensing@ks.example'],
    'privileges_emails': ['privileges@ks.example'],
    'discipline_emails': ['enforcement@ks.example'],
    'administrator': AdministratorOut.model_json_schema()['examples'][0],
}


class StateSettingsOut(BaseModel):
    """A state's settings, with the privilege fee in force today (None until one is set)."""

    model_config = ConfigDict(json_schema_extra=example(**_SETTINGS_EXAMPLE))

    status: StateStatusOut
    privilege_fee_cents: int | None
    jurisprudence_requirement: ProofRequirement
    supervision_agreement_requirement: ProofRequirement
    prescriptive_authority_requirement: ProofRequirement
    other_compliance_requirement: ProofRequirement
    practice_requirements_url: str | None
    applications_emails: list[str]
    privileges_emails: list[str]
    discipline_emails: list[str]
    administrator: AdministratorOut | None


class MemberContactOut(BaseModel):
    """One member state in the contacts directory; ``contact`` is None until the state adds one."""

    model_config = ConfigDict(
        json_schema_extra=example(
            state_code='KS',
            state_name='Kansas',
            contact=AdministratorOut.model_json_schema()['examples'][0],
        )
    )

    state_code: str
    state_name: str
    contact: AdministratorOut | None


class CompactSettingsOut(BaseModel):
    """The Commission's fee per privilege in force today, and every state's standing, by name."""

    model_config = ConfigDict(
        json_schema_extra=example(
            compact_fee_cents=1000, states=[StateStatusOut.model_json_schema()['examples'][0]]
        )
    )

    compact_fee_cents: int
    states: list[StateStatusOut]


class CompactFeeIn(BaseModel):
    """The Commission's fee per privilege, from today."""

    model_config = ConfigDict(extra='forbid')

    amount_cents: FeeCents


_DIRECTORY_DESCRIPTION = (
    "Every member state's contact for other states, by state name. Staff in member states and "
    'the Commission see it; PAs and the public cannot.'
)


@states.get(
    '/settings',
    name='Get state settings',
    description="The state's fee in force today, what a PA must provide, its practice requirements link, who gets its emails, and its contact for other states.",
)
async def get_state_settings(
    state_code: StateCode,
    _caller: Annotated[User, require(Permission.ADMIN, state_param='state_code')],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Data[StateSettingsOut]:
    """Return a state's settings to its administrator."""
    state = await _get_state_or_404(session, state_code, member=True)
    return Data(data=await _state_settings_response(session, state))


@states.put(
    '/settings',
    name='Save state settings',
    description=(
        'Replaces the settings with the form given. A new fee takes effect today; earlier fees '
        'are kept. A form that matches the stored settings changes nothing.'
    ),
)
async def save_my_state_settings(
    state_code: StateCode,
    body: StateSettingsIn,
    _caller: Annotated[User, require(Permission.ADMIN, state_param='state_code')],
    ctx: Annotated[ChangeContext, Depends(get_change_context)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Data[StateSettingsOut]:
    """A state's administrator saves their own state's settings."""
    state = await _get_state_or_404(session, state_code, member=True, for_update=True)
    today = await get_compact_today(session)
    requested = _state_settings_from_request(body)
    stored = await read_state_settings(session, state, today=today)
    if not _is_unchanged(requested, stored):
        await save_state_settings(session, ctx, state, requested, today=today)
        await session.commit()
    return Data(data=await _state_settings_response(session, state))


@states.get(
    '/member-contacts', name='List member state contacts', description=_DIRECTORY_DESCRIPTION
)
async def list_member_contacts_for_state(
    state_code: StateCode,
    _caller: Annotated[User, require(Permission.READ_GENERAL, state_param='state_code')],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Data[list[MemberContactOut]]:
    """Return every member state's contact to staff in a member state; staff in a state that is not a member get 404."""
    await _get_state_or_404(session, state_code, member=True)
    return Data(data=await _member_contacts_response(session))


@commission.get(
    '/settings',
    name='Get the compact settings',
    description="The Commission's fee per privilege in force today, and every state's standing in the compact, by name.",
)
async def get_compact_settings(
    _caller: Annotated[User, require(Permission.COMPACT_ADMIN)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Data[CompactSettingsOut]:
    """Every state, members or not, so the Commission can add a member."""
    return Data(data=await _compact_settings(session))


@commission.put(
    '/fee',
    name='Save the compact fee',
    description='The Commission fee a PA pays per privilege, with the state fee. It takes effect today; earlier fees are kept.',
)
async def save_compact_fee(
    body: CompactFeeIn,
    _caller: Annotated[User, require(Permission.COMPACT_ADMIN)],
    ctx: Annotated[ChangeContext, Depends(get_change_context)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Data[CompactSettingsOut]:
    """The Commission saves its fee."""
    await set_compact_fee(
        session, ctx, amount_cents=body.amount_cents, today=await get_compact_today(session)
    )
    await session.commit()
    return Data(data=await _compact_settings(session))


@commission.get(
    '/states/{state_code}',
    name='Get any state settings',
    responses=_NOT_FOUND,
    description="Any state's settings and its standing in the compact.",
)
async def get_any_state_settings(
    state_code: StateCode,
    _caller: Annotated[User, require(Permission.COMPACT_ADMIN)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Data[StateSettingsOut]:
    """Any state's settings, for the Commission."""
    state = await _get_state_or_404(session, state_code)
    return Data(data=await _state_settings_response(session, state))


@commission.put(
    '/states/{state_code}',
    name='Save any state settings',
    responses=_REFUSED,
    description=(
        "Replaces a state's settings, and its membership and whether it can be a state of "
        'qualifying license, which only the Commission sets. A live state stays both.'
    ),
)
async def save_any_state_settings(
    state_code: StateCode,
    body: CommissionStateSettingsIn,
    _caller: Annotated[User, require(Permission.COMPACT_ADMIN)],
    ctx: Annotated[ChangeContext, Depends(get_change_context)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Data[StateSettingsOut]:
    """The Commission saves any state's settings and membership."""
    state = await _get_state_or_404(session, state_code, for_update=True)
    today = await get_compact_today(session)
    requested = _state_settings_from_request(body)
    # The note says why a state cannot be a state of qualifying license yet, so one that can keeps none.
    membership = Membership(
        member_effective_on=body.member_effective_on,
        can_be_sql=body.can_be_sql,
        can_be_sql_note=None if body.can_be_sql else body.can_be_sql_note or None,
    )
    stored = await read_state_settings(session, state, today=today)
    if _is_unchanged(requested, stored) and membership == _stored_membership(state):
        return Data(data=await _state_settings_response(session, state))
    try:
        await save_state_settings(
            session, ctx, state, requested, today=today, membership=membership
        )
    except SettingsError as error:
        # Nothing from a refused save may be committed later in this session.
        await session.rollback()
        raise AppError(409, ErrorCode.InvalidTransition, [str(error)]) from error
    await session.commit()
    return Data(data=await _state_settings_response(session, state))


@commission.post(
    '/states/{state_code}/go-live',
    name='Make a state live',
    responses=_REFUSED,
    description=(
        'Lets PAs pick the state. It cannot be undone. Only a member can go live, once its '
        'membership has started, it can be a state of qualifying license, and it has a privilege '
        'fee in force.'
    ),
)
async def make_state_live(
    state_code: StateCode,
    _caller: Annotated[User, require(Permission.COMPACT_ADMIN)],
    ctx: Annotated[ChangeContext, Depends(get_change_context)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Data[StateSettingsOut]:
    """The Commission makes a member state live."""
    state = await _get_state_or_404(session, state_code, for_update=True)
    try:
        await make_live(session, ctx, state, today=await get_compact_today(session))
    except SettingsError as error:
        await session.rollback()
        raise AppError(409, ErrorCode.InvalidTransition, [str(error)]) from error
    await session.commit()
    return Data(data=await _state_settings_response(session, state))


@commission.get(
    '/member-contacts',
    name='List member state contacts for the Commission',
    description=_DIRECTORY_DESCRIPTION,
)
async def list_member_contacts_for_commission(
    _caller: Annotated[User, require(Permission.COMPACT_ADMIN)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Data[list[MemberContactOut]]:
    """Return every member state's contact to Commission staff."""
    return Data(data=await _member_contacts_response(session))


async def _get_state_or_404(
    session: AsyncSession, state_code: str, *, member: bool = False, for_update: bool = False
) -> State:
    """Return the state, or raise 404. ``member`` also refuses a state that is not a member: its staff have nothing to configure."""
    state = await session.get(State, state_code.upper(), with_for_update=for_update)
    if state is None or (member and not state.is_member):
        kind = 'member state' if member else 'state'
        raise AppError(404, ErrorCode.NotFound, [f'No such {kind}: {state_code.upper()}'])
    return state


def _state_settings_from_request(body: StateSettingsIn) -> StateSettings:
    administrator = body.administrator
    return StateSettings(
        privilege_fee_cents=body.privilege_fee_cents,
        requirements=Requirements(
            jurisprudence=body.jurisprudence_requirement,
            supervision_agreement=body.supervision_agreement_requirement,
            prescriptive_authority=body.prescriptive_authority_requirement,
            other_compliance=body.other_compliance_requirement,
        ),
        practice_requirements_url=body.practice_requirements_url,
        email_lists={
            ContactPurpose.APPLICATIONS: tuple(body.applications_emails),
            ContactPurpose.PRIVILEGES: tuple(body.privileges_emails),
            ContactPurpose.DISCIPLINE: tuple(body.discipline_emails),
        },
        administrator=AdministratorContact(
            name=administrator.name, email=administrator.email, phone=administrator.phone or None
        )
        if administrator
        else None,
    )


def _is_unchanged(requested: StateSettings, stored: StateSettings) -> bool:
    """Whether saving ``requested`` would leave the ``stored`` settings as they are.

    An empty fee leaves the fee as it is, and the order of an email list and any address given
    twice do not matter, since each address is stored once.
    """
    fee = requested.privilege_fee_cents
    return _with_sorted_email_lists(
        replace(requested, privilege_fee_cents=stored.privilege_fee_cents if fee is None else fee)
    ) == _with_sorted_email_lists(stored)


def _stored_membership(state: State) -> Membership:
    """Return the membership stored on ``state``, to compare with the one the Commission sends."""
    return Membership(
        member_effective_on=state.member_effective_on,
        can_be_sql=state.can_be_sql,
        can_be_sql_note=state.can_be_sql_note,
    )


def _with_sorted_email_lists(settings: StateSettings) -> StateSettings:
    """Return ``settings`` with each email list sorted and without repeats, for comparing."""
    lists = {
        purpose: tuple(sorted(set(emails))) for purpose, emails in settings.email_lists.items()
    }
    return replace(settings, email_lists=lists)


async def _state_settings_response(session: AsyncSession, state: State) -> StateSettingsOut:
    settings = await read_state_settings(session, state, today=await get_compact_today(session))
    requirements = settings.requirements
    administrator = settings.administrator
    return StateSettingsOut(
        status=StateStatusOut.model_validate(state),
        privilege_fee_cents=settings.privilege_fee_cents,
        jurisprudence_requirement=requirements.jurisprudence,
        supervision_agreement_requirement=requirements.supervision_agreement,
        prescriptive_authority_requirement=requirements.prescriptive_authority,
        other_compliance_requirement=requirements.other_compliance,
        practice_requirements_url=settings.practice_requirements_url,
        applications_emails=list(settings.email_lists[ContactPurpose.APPLICATIONS]),
        privileges_emails=list(settings.email_lists[ContactPurpose.PRIVILEGES]),
        discipline_emails=list(settings.email_lists[ContactPurpose.DISCIPLINE]),
        administrator=AdministratorOut.model_validate(administrator) if administrator else None,
    )


async def _compact_settings(session: AsyncSession) -> CompactSettingsOut:
    today = await get_compact_today(session)
    fee = await fee_cents_in_force(session, state_code=None, fee_type=FeeType.PRIVILEGE, on=today)
    all_states = (await session.scalars(select(State).order_by(col(State.name)))).all()
    return CompactSettingsOut(
        compact_fee_cents=fee, states=[StateStatusOut.model_validate(state) for state in all_states]
    )


async def _member_contacts_response(session: AsyncSession) -> list[MemberContactOut]:
    return [
        MemberContactOut(
            state_code=member.state_code,
            state_name=member.state_name,
            contact=AdministratorOut.model_validate(member.contact) if member.contact else None,
        )
        for member in await list_member_contacts(session)
    ]
