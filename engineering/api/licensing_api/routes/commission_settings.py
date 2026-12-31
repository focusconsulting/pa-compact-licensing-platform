"""The Commission's settings routes: its fee per privilege, every state's membership and live
status, any state's settings and the membership only the Commission sets, making a state live,
and the list of every member state's contact.

Commission staff have no standing in a state's own routes: they do not work for the state and
hold no grant there. So these routes repeat, for the Commission, the routes a state's staff use
to read and save their state's settings and to list the member contacts. Making a state live is
a ``POST`` to ``/go-live`` and not a field of the settings form, because it cannot be undone.
"""

from __future__ import annotations

from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.consts import StateCodeInPath
from licensing_api.context import ChangeContext, get_change_context
from licensing_api.days import get_compact_today
from licensing_api.dependencies import get_db_session
from licensing_api.errors import AppError, ErrorCode, ErrorResponse
from licensing_api.permissions import Permission, require
from licensing_api.repo.commission_settings import make_state_live, set_compact_fee
from licensing_api.repo.fee import FeeType, get_fee_cents_in_force
from licensing_api.repo.state import State
from licensing_api.repo.state_settings import (
    Membership,
    SettingsError,
    read_state_settings,
    save_state_settings,
)
from licensing_api.repo.user import User
from licensing_api.responses import Data, example
from licensing_api.routes.state_settings import (
    MEMBER_CONTACTS_DESCRIPTION,
    FeeCents,
    MemberContactOut,
    StateSettingsIn,
    StateSettingsOut,
    StateStatusOut,
    build_member_contacts_response,
    build_state_settings_from_request,
    build_state_settings_response,
    get_state_or_404,
    settings_are_unchanged,
)

router = APIRouter()

# The errors the Commission's routes for one state return, so the generated client has their type.
_STATE_NOT_FOUND_RESPONSE: dict[int | str, dict[str, Any]] = {
    404: {'model': ErrorResponse, 'description': 'No such state'}
}
_NOT_FOUND_OR_REFUSED_RESPONSES: dict[int | str, dict[str, Any]] = _STATE_NOT_FOUND_RESPONSE | {
    409: {'model': ErrorResponse, 'description': "A change the state's membership does not allow"}
}


class CommissionStateSettingsIn(StateSettingsIn):
    """A state's settings form as the Commission sees it, with what only the Commission sets."""

    member_effective_on: date | None
    can_be_qualifying_license_state: bool
    can_be_qualifying_license_state_note: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] | None
    )


class CompactSettingsOut(BaseModel):
    """The Commission's fee per privilege in force today, and every state's membership, by name."""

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


@router.get(
    '/settings',
    name='Get the compact settings',
    description="The Commission's fee per privilege in force today, and every state's membership of the compact, by name.",
)
async def get_compact_settings(
    _caller: Annotated[User, require(Permission.COMPACT_ADMIN)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Data[CompactSettingsOut]:
    """Return the Commission's fee and every state's membership. States that are not members are included, so the Commission can add one."""
    return Data(data=await _build_compact_settings_response(session))


@router.put(
    '/fee',
    name='Save the compact fee',
    description=(
        'The Commission fee a PA pays per privilege, with the state fee. It takes effect today; '
        'earlier fees are kept. The amount already in force changes nothing.'
    ),
)
async def save_compact_fee(
    body: CompactFeeIn,
    _caller: Annotated[User, require(Permission.COMPACT_ADMIN)],
    ctx: Annotated[ChangeContext, Depends(get_change_context)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Data[CompactSettingsOut]:
    """Save the Commission's fee per privilege from today, and return the compact settings."""
    today = await get_compact_today(session)
    in_force = await get_fee_cents_in_force(
        session, state_code=None, fee_type=FeeType.PRIVILEGE, on=today
    )
    if body.amount_cents != in_force:
        await set_compact_fee(session, ctx, amount_cents=body.amount_cents, today=today)
        await session.commit()
    return Data(data=await _build_compact_settings_response(session))


@router.get(
    '/states/{state_code}',
    name='Get any state settings',
    responses=_STATE_NOT_FOUND_RESPONSE,
    description="Any state's settings and its membership of the compact.",
)
async def get_any_state_settings(
    state_code: StateCodeInPath,
    _caller: Annotated[User, require(Permission.COMPACT_ADMIN)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Data[StateSettingsOut]:
    """Return any state's settings to the Commission."""
    state = await get_state_or_404(session, state_code)
    return Data(data=await build_state_settings_response(session, state))


@router.put(
    '/states/{state_code}',
    name='Save any state settings',
    responses=_NOT_FOUND_OR_REFUSED_RESPONSES,
    description=(
        "Replaces a state's settings, and its membership and whether it can be a state of "
        'qualifying license, which only the Commission sets. A live state stays both.'
    ),
)
async def save_any_state_settings(
    state_code: StateCodeInPath,
    body: CommissionStateSettingsIn,
    _caller: Annotated[User, require(Permission.COMPACT_ADMIN)],
    ctx: Annotated[ChangeContext, Depends(get_change_context)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Data[StateSettingsOut]:
    """Save any state's settings and membership for the Commission, and return the settings as stored."""
    state = await get_state_or_404(session, state_code, for_update=True)
    today = await get_compact_today(session)
    requested = build_state_settings_from_request(body)
    # The note says why a state cannot be a state of qualifying license yet, so one that can keeps none.
    membership = Membership(
        member_effective_on=body.member_effective_on,
        can_be_qualifying_license_state=body.can_be_qualifying_license_state,
        can_be_qualifying_license_state_note=None
        if body.can_be_qualifying_license_state
        else body.can_be_qualifying_license_state_note or None,
    )
    stored = await read_state_settings(session, state, today=today)
    if settings_are_unchanged(requested, stored) and membership == _get_stored_membership(state):
        return Data(data=await build_state_settings_response(session, state))
    try:
        await save_state_settings(
            session, ctx, state, requested, today=today, membership=membership
        )
    except SettingsError as error:
        # Nothing from a refused save may be committed later in this session.
        await session.rollback()
        raise AppError(409, ErrorCode.InvalidTransition, [str(error)]) from error
    await session.commit()
    return Data(data=await build_state_settings_response(session, state))


@router.post(
    '/states/{state_code}/go-live',
    name='Make a state live',
    responses=_NOT_FOUND_OR_REFUSED_RESPONSES,
    description=(
        'Lets PAs pick the state. It cannot be undone. Only a member can go live, once its '
        'membership has started, it can be a state of qualifying license, and it has a privilege '
        'fee in force.'
    ),
)
async def make_any_state_live(
    state_code: StateCodeInPath,
    _caller: Annotated[User, require(Permission.COMPACT_ADMIN)],
    ctx: Annotated[ChangeContext, Depends(get_change_context)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Data[StateSettingsOut]:
    """Make a member state live for the Commission, and return the state's settings."""
    state = await get_state_or_404(session, state_code, for_update=True)
    try:
        await make_state_live(session, ctx, state, today=await get_compact_today(session))
    except SettingsError as error:
        await session.rollback()
        raise AppError(409, ErrorCode.InvalidTransition, [str(error)]) from error
    await session.commit()
    return Data(data=await build_state_settings_response(session, state))


@router.get(
    '/member-contacts',
    name='List member state contacts for the Commission',
    description=MEMBER_CONTACTS_DESCRIPTION,
)
async def list_member_contacts_for_commission(
    _caller: Annotated[User, require(Permission.COMPACT_ADMIN)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Data[list[MemberContactOut]]:
    """Return every member state's contact to Commission staff."""
    return Data(data=await build_member_contacts_response(session))


def _get_stored_membership(state: State) -> Membership:
    """Return the membership stored on ``state``, to compare with the one the Commission sends."""
    return Membership(
        member_effective_on=state.member_effective_on,
        can_be_qualifying_license_state=state.can_be_qualifying_license_state,
        can_be_qualifying_license_state_note=state.can_be_qualifying_license_state_note,
    )


async def _build_compact_settings_response(session: AsyncSession) -> CompactSettingsOut:
    """Build the response with the Commission's fee in force today and every state, by name."""
    today = await get_compact_today(session)
    fee = await get_fee_cents_in_force(
        session, state_code=None, fee_type=FeeType.PRIVILEGE, on=today
    )
    all_states = (await session.scalars(select(State).order_by(col(State.name)))).all()
    return CompactSettingsOut(
        compact_fee_cents=fee, states=[StateStatusOut.model_validate(state) for state in all_states]
    )
