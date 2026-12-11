"""Routes for the PA's own profile: the personal details the first step of the application collects (Rule 4 §4.3(c)).

The practitioner record keeps its fields in groups, such as identity and residence, and
records for each group who entered it and which state verified it. Each change a PA makes
writes history and the ``practitioner.profile_changed`` event, and records the PA as the one
who entered the group of fields that changed. It does not clear a state's verification of
that group.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.context import ChangeContext, get_change_context
from licensing_api.dependencies import get_db_session
from licensing_api.errors import AppError, ErrorCode
from licensing_api.permissions import Permission, require
from licensing_api.practitioners import get_own_practitioner
from licensing_api.repo import history
from licensing_api.repo.base import utc_now
from licensing_api.repo.domain_event import EventType, emit_event
from licensing_api.repo.practitioner import Practitioner, PractitionerOtherName
from licensing_api.repo.user import User
from licensing_api.responses import Data, example

me = APIRouter(prefix='/profile')

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]

# The profile fields in each group of the practitioner record. When a PA changes one, the PA is
# recorded in that group's ``<group>_entered_by`` column.
_PROFILE_FIELDS_BY_GROUP = {
    'identity': ('date_of_birth',),
    'residence': (
        'residence_line1',
        'residence_line2',
        'residence_city',
        'residence_region',
        'residence_postal_code',
        'residence_country_code',
    ),
    'certification': ('nccpa_certification_number',),
}

# Once a state has verified these groups, only the state changes them. The PA can still change
# their address: under Rule 4 §4.3(c) the state verifies and submits the data, and under §4.3(e)
# the PA reports address changes.
_FIELDS_FIXED_ONCE_VERIFIED_BY_GROUP = {
    'identity': ('date_of_birth', 'other_names'),
    'certification': ('nccpa_certification_number',),
}


class Residence(BaseModel):
    """The PA's primary residence, where legal papers can be served by mail (Rule 3 §3.4(a)(3))."""

    model_config = ConfigDict(extra='forbid')

    line1: Text
    line2: Text | None = None
    city: Text
    region: Text | None = None
    postal_code: Text | None = None
    # US only: legal papers are served by mail at this address.
    country_code: Annotated[str, StringConstraints(pattern=r'^US$')]


class OtherName(BaseModel):
    """A name the PA uses or has used. ``last_name`` is required."""

    model_config = ConfigDict(extra='forbid')

    first_name: Text | None = None
    middle_name: Text | None = None
    last_name: Text
    name_suffix: Text | None = None


_RESIDENCE_EXAMPLE = {
    'line1': '100 Sample Street',
    'line2': None,
    'city': 'Sample City',
    'region': 'KS',
    'postal_code': '66601',
    'country_code': 'US',
}


class Verification(BaseModel):
    """The state that verified a field, and when."""

    state_code: str
    verified_at: datetime


class ProfileOut(BaseModel):
    """The profile fields the application's first step shows. ``residence`` is null until the PA enters one."""

    model_config = ConfigDict(
        json_schema_extra=example(
            legal_first_name='Jordan',
            legal_last_name='Sample',
            date_of_birth=date(1988, 3, 14),
            residence=_RESIDENCE_EXAMPLE,
            nccpa_certification_number='1234567',
            other_names=[],
            verified={
                'nccpa_certification_number': {
                    'state_code': 'KS',
                    'verified_at': '2026-10-20T15:00:00Z',
                }
            },
        )
    )

    legal_first_name: str | None
    legal_last_name: str | None
    date_of_birth: date | None
    residence: Residence | None
    nccpa_certification_number: str | None
    other_names: list[OtherName]
    # Each field a state has verified; changing one is `409 VERIFIED_BY_STATE`.
    verified: dict[str, Verification]


class ProfileUpdate(BaseModel):
    """Fields to change. Omitted fields keep their value; ``other_names`` replaces the whole list."""

    model_config = ConfigDict(
        extra='forbid',
        json_schema_extra=example(
            date_of_birth=date(1988, 3, 14),
            residence=_RESIDENCE_EXAMPLE,
            nccpa_certification_number='1234567',
            other_names=[{'last_name': 'Smith'}],
        ),
    )

    date_of_birth: date | None = None
    residence: Residence | None = None
    nccpa_certification_number: Text | None = None
    other_names: list[OtherName] | None = None


@me.get('', name='Get my profile', description='Your profile, as the application shows it.')
async def get_my_profile(
    caller: Annotated[User, require(Permission.MANAGE_OWN_RECORD)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Data[ProfileOut]:
    """Return the caller's profile. The legal names in it come from the PA's registration and cannot be changed here."""
    practitioner = await get_own_practitioner(session, caller)
    return Data(data=await _profile_response(session, practitioner))


@me.patch(
    '',
    name='Save my profile',
    description=(
        'Changes your date of birth, residence address, NCCPA certification number, or other names. '
        'Once your state has verified a field it is listed in `verified`, and only the state '
        'changes it: `409 VERIFIED_BY_STATE`. A verified date of birth or NCCPA number that is still '
        'empty can be filled in. Your address stays yours to change, in the US only.'
    ),
)
async def save_my_profile(
    body: ProfileUpdate,
    caller: Annotated[User, require(Permission.MANAGE_OWN_RECORD)],
    ctx: Annotated[ChangeContext, Depends(get_change_context)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Data[ProfileOut]:
    """Save changes to the caller's profile.

    Writes one history row for the practitioner and one for each name added or removed, and
    emits one event if anything changed.
    """
    practitioner = await get_own_practitioner(session, caller, for_update=True)
    fixed = await _find_changes_to_verified_fields(session, practitioner, body)
    if fixed:
        raise AppError(409, ErrorCode.VerifiedByState, fixed)
    before = history.snapshot_entity(practitioner)
    changes = body.model_dump(exclude_unset=True, exclude={'residence', 'other_names'})
    if body.residence is not None:
        changes |= {f'residence_{k}': v for k, v in body.residence.model_dump().items()}
    for name, value in changes.items():
        setattr(practitioner, name, value)
    after = history.snapshot_entity(practitioner)
    for group, fields in _PROFILE_FIELDS_BY_GROUP.items():
        if any(before[f] != after[f] for f in fields):
            setattr(practitioner, f'{group}_entered_by', ctx.user_id)
    names_changed = body.other_names is not None and await _replace_other_names(
        session, ctx, practitioner, body.other_names
    )
    if names_changed:
        practitioner.identity_entered_by = ctx.user_id
    practitioner.updated_by = ctx.user_id
    recorded = await history.write_history(session, ctx, practitioner, before=before)
    if recorded is not None or names_changed:
        await emit_event(session, ctx, EventType.PRACTITIONER_PROFILE_CHANGED, practitioner)
    await session.commit()
    return Data(data=await _profile_response(session, practitioner))


def _get_field_verifications(practitioner: Practitioner) -> dict[str, Verification]:
    return {
        field: Verification(
            state_code=getattr(practitioner, f'{group}_verified_by_state'),
            verified_at=getattr(practitioner, f'{group}_verified_at'),
        )
        for group, fields in _FIELDS_FIXED_ONCE_VERIFIED_BY_GROUP.items()
        if getattr(practitioner, f'{group}_verified_at') is not None
        for field in fields
    }


async def _find_changes_to_verified_fields(
    session: AsyncSession, practitioner: Practitioner, body: ProfileUpdate
) -> list[str]:
    """The verified fields ``body`` would change.

    Sending a verified field's current value is not a change, and filling in one that is empty is
    allowed: a state's import can mark a group verified before every field in it is known.
    """
    changed = []
    for field in _get_field_verifications(practitioner):
        if field not in body.model_fields_set:
            continue
        if field == 'other_names':
            kept = {
                _name_parts(n) for n in await _get_current_other_names(session, practitioner.id)
            }
            if {_name_parts(n) for n in body.other_names or []} != kept:
                changed.append(field)
        elif getattr(practitioner, field) is not None and getattr(body, field) != getattr(
            practitioner, field
        ):
            changed.append(field)
    return changed


async def _get_current_other_names(
    session: AsyncSession, practitioner_id: int | None
) -> list[PractitionerOtherName]:
    statement = (
        select(PractitionerOtherName)
        .where(
            col(PractitionerOtherName.practitioner_id) == practitioner_id,
            col(PractitionerOtherName.removed_at).is_(None),
        )
        .order_by(col(PractitionerOtherName.id))
    )
    return list((await session.scalars(statement)).all())


def _name_parts(name: PractitionerOtherName | OtherName) -> tuple[str | None, ...]:
    """Return the four parts of a name as a tuple, so that two names can be compared."""
    return (name.first_name, name.middle_name, name.last_name, name.name_suffix)


async def _replace_other_names(
    session: AsyncSession, ctx: ChangeContext, practitioner: Practitioner, wanted: list[OtherName]
) -> bool:
    """Make the PA's other names match ``wanted``, and return whether anything changed.

    A name that is no longer listed is marked removed, a new name is added, and a name
    listed again is left alone. Each addition and removal writes a history row.
    """
    current = await _get_current_other_names(session, practitioner.id)
    wanted_keys = {_name_parts(n) for n in wanted}
    kept_keys = {_name_parts(n) for n in current}
    changed = False
    for name in current:
        if _name_parts(name) not in wanted_keys:
            snapshot = history.snapshot_entity(name)
            name.removed_at = utc_now()
            name.updated_by = ctx.user_id
            await history.write_history(session, ctx, name, before=snapshot)
            changed = True
    for name in wanted:
        if _name_parts(name) not in kept_keys:
            kept_keys.add(_name_parts(name))
            row = PractitionerOtherName(
                practitioner_id=practitioner.id,  # type: ignore[arg-type]  # a loaded practitioner has an id
                created_by=ctx.user_id,
                **name.model_dump(),
            )
            session.add(row)
            await history.write_history(session, ctx, row, before=None)
            changed = True
    return changed


async def _profile_response(session: AsyncSession, practitioner: Practitioner) -> ProfileOut:
    residence = None
    if practitioner.residence_line1 is not None:
        # Not validated: staff or an import may have entered a partial address.
        residence = Residence.model_construct(
            line1=practitioner.residence_line1,
            line2=practitioner.residence_line2,
            city=practitioner.residence_city,
            region=practitioner.residence_region,
            postal_code=practitioner.residence_postal_code,
            country_code=practitioner.residence_country_code,
        )
    names = await _get_current_other_names(session, practitioner.id)
    return ProfileOut(
        legal_first_name=practitioner.legal_first_name,
        legal_last_name=practitioner.legal_last_name,
        date_of_birth=practitioner.date_of_birth,
        residence=residence,
        nccpa_certification_number=practitioner.nccpa_certification_number,
        other_names=[OtherName.model_validate(n, from_attributes=True) for n in names],
        verified=_get_field_verifications(practitioner),
    )
