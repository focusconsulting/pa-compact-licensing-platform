"""A state's settings routes: what a state's administrator configures, and the list of every
member state's contact, for staff in a member state.

The request and response models and the helpers here are shared with the Commission's routes in
``commission_settings.py``, which reach the same settings for any state.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy.ext.asyncio import AsyncSession

from licensing_api.consts import StateCodeInPath
from licensing_api.context import ChangeContext, get_change_context
from licensing_api.days import get_compact_today
from licensing_api.dependencies import get_db_session
from licensing_api.errors import AppError, ErrorCode
from licensing_api.permissions import Permission, require
from licensing_api.repo.state import ProofRequirement, State
from licensing_api.repo.state_contact import ContactPurpose
from licensing_api.repo.state_settings import (
    AdministratorContact,
    Requirements,
    StateSettings,
    list_member_contacts,
    read_state_settings,
    save_state_settings,
)
from licensing_api.repo.user import User
from licensing_api.responses import Data, example

states = APIRouter()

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


MEMBER_CONTACTS_DESCRIPTION = (
    "Every member state's contact for other states, by state name. Staff in member states and "
    'the Commission see it; PAs and the public cannot.'
)


@states.get(
    '/settings',
    name='Get state settings',
    description="The state's fee in force today, what a PA must provide, its practice requirements link, who gets its emails, and its contact for other states.",
)
async def get_state_settings(
    state_code: StateCodeInPath,
    _caller: Annotated[User, require(Permission.ADMIN, state_param='state_code')],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Data[StateSettingsOut]:
    """Return a state's settings to its administrator."""
    state = await get_state_or_404(session, state_code, member=True)
    return Data(data=await build_state_settings_response(session, state))


@states.put(
    '/settings',
    name='Save state settings',
    description=(
        'Replaces the settings with the form given. A new fee takes effect today; earlier fees '
        'are kept. A form that matches the stored settings changes nothing.'
    ),
)
async def save_state_settings_for_state(
    state_code: StateCodeInPath,
    body: StateSettingsIn,
    _caller: Annotated[User, require(Permission.ADMIN, state_param='state_code')],
    ctx: Annotated[ChangeContext, Depends(get_change_context)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Data[StateSettingsOut]:
    """Save a state's settings for its administrator, and return them as stored."""
    state = await get_state_or_404(session, state_code, member=True, for_update=True)
    today = await get_compact_today(session)
    requested = build_state_settings_from_request(body)
    stored = await read_state_settings(session, state, today=today)
    if not settings_are_unchanged(requested, stored):
        await save_state_settings(session, ctx, state, requested, today=today)
        await session.commit()
    return Data(data=await build_state_settings_response(session, state))


@states.get(
    '/member-contacts', name='List member state contacts', description=MEMBER_CONTACTS_DESCRIPTION
)
async def list_member_contacts_for_state(
    state_code: StateCodeInPath,
    _caller: Annotated[User, require(Permission.READ_GENERAL, state_param='state_code')],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Data[list[MemberContactOut]]:
    """Return every member state's contact to staff in a member state; staff in a state that is not a member get 404."""
    await get_state_or_404(session, state_code, member=True)
    return Data(data=await build_member_contacts_response(session))


async def get_state_or_404(
    session: AsyncSession, state_code: str, *, member: bool = False, for_update: bool = False
) -> State:
    """Return the state, or raise 404. ``member`` also refuses a state that is not a member: its staff have nothing to configure."""
    state = await session.get(State, state_code.upper(), with_for_update=for_update)
    if state is None or (member and not state.is_member):
        kind = 'member state' if member else 'state'
        raise AppError(404, ErrorCode.NotFound, [f'No such {kind}: {state_code.upper()}'])
    return state


def build_state_settings_from_request(body: StateSettingsIn) -> StateSettings:
    """Return the settings in a request's form, ready to compare with those stored or to save."""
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


def settings_are_unchanged(requested: StateSettings, stored: StateSettings) -> bool:
    """Return whether saving ``requested`` would leave the ``stored`` settings as they are.

    An empty fee leaves the fee as it is, and the order of an email list and any address given
    twice do not matter, since each address is stored once.
    """
    fee = requested.privilege_fee_cents
    return _with_sorted_email_lists(
        replace(requested, privilege_fee_cents=stored.privilege_fee_cents if fee is None else fee)
    ) == _with_sorted_email_lists(stored)


def _with_sorted_email_lists(settings: StateSettings) -> StateSettings:
    """Return ``settings`` with each email list sorted and without repeats, for comparing."""
    lists = {
        purpose: tuple(sorted(set(emails))) for purpose, emails in settings.email_lists.items()
    }
    return replace(settings, email_lists=lists)


async def build_state_settings_response(session: AsyncSession, state: State) -> StateSettingsOut:
    """Return ``state``'s settings as stored, with its membership and live status and the privilege fee in force today."""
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


async def build_member_contacts_response(session: AsyncSession) -> list[MemberContactOut]:
    """Return every member state, by name, with its contact for other states or None."""
    return [
        MemberContactOut(
            state_code=member.state_code,
            state_name=member.state_name,
            contact=AdministratorOut.model_validate(member.contact) if member.contact else None,
        )
        for member in await list_member_contacts(session)
    ]
