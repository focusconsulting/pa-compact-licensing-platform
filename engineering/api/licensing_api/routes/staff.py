"""Staff accounts: create them, change what they may do in a state, deactivate them, send their
invitation again, and reset their authenticator app. The Commission also resets a PA's.

A state's administrators manage their own state's staff, under ``/states/{state_code}/staff``
(Rule 4 §4.6(a): a state's access is to its own records). The Commission manages any state's
staff under ``/commission``, and the system operator manages Commission accounts under
``/admin/staff``. A user outside the route's scope is ``404``, whatever the reason.

Each change writes an audit log entry naming the caller. Creating a user, sending their invitation
again, and resetting their authenticator also emit an event, and the Worker makes the Cognito call.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy.ext.asyncio import AsyncSession

from licensing_api.consts import StateCodeInPath
from licensing_api.context import ChangeContext, get_change_context
from licensing_api.dependencies import get_db_session
from licensing_api.errors import AppError, ErrorCode
from licensing_api.permissions import (
    COMMISSION_KEY,
    GRANTABLE_PERMISSIONS,
    Permission,
    Role,
    require,
)
from licensing_api.repo import user as users
from licensing_api.repo.audit_log import write_audit_entry
from licensing_api.repo.domain_event import EventType, emit_event
from licensing_api.repo.state import State
from licensing_api.repo.user import User
from licensing_api.responses import Data, example

states = APIRouter(prefix='/staff')
commission = APIRouter(prefix='/states/{state_code}/staff')
commission_users = APIRouter(prefix='/users')
admin = APIRouter(prefix='/staff')

# Lowercased, so one person cannot be created twice under different capitalisations.
Email = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, to_lower=True, max_length=254, pattern=r'^[^@\s]+@[^@\s]+\.[^@\s]+$'
    ),
]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]

_STATE_ROLES = (Role.STATE_STAFF, Role.STATE_ADMIN)
# Whose authenticator the Commission may reset: every PA, and every staff account below the
# system operator.
_RESETTABLE_ROLES = (*_STATE_ROLES, Role.COMPACT_ADMIN, Role.LICENSEE)

_EMAIL = 'jo.smith@ks.example.gov'


class NewCommissionStaff(BaseModel):
    """A Commission staff member (``compact_admin``) to create. The only grant is ``read_ssn``."""

    model_config = ConfigDict(
        extra='forbid',
        json_schema_extra=example(
            email='sam.lee@example.org', given_name='Sam', family_name='Lee', grants=[]
        ),
    )

    email: Email
    given_name: Name
    family_name: Name
    grants: list[Permission] = Field(default_factory=list)


class NewStateStaff(NewCommissionStaff):
    """A state staff member to create. ``grants`` are what they may do in the state."""

    model_config = ConfigDict(
        json_schema_extra=example(
            email=_EMAIL,
            given_name='Jo',
            family_name='Smith',
            role=Role.STATE_STAFF,
            grants=[Permission.WRITE, Permission.READ_PRIVATE],
        ),
    )

    role: Literal[Role.STATE_STAFF, Role.STATE_ADMIN]


class Grants(BaseModel):
    """The grants that replace the user's current ones in this state (or under ``*``)."""

    model_config = ConfigDict(
        extra='forbid', json_schema_extra=example(email=_EMAIL, grants=[Permission.READ_PRIVATE])
    )

    email: Email
    grants: list[Permission]


class StaffRef(BaseModel):
    """The staff member to act on. Emails go in the body, so they stay out of URLs and logs."""

    model_config = ConfigDict(extra='forbid', json_schema_extra=example(email=_EMAIL))

    email: Email


class StaffOut(BaseModel):
    """A staff account. ``grants`` are those held in the route's state, or under ``*``."""

    model_config = ConfigDict(
        json_schema_extra=example(
            email=_EMAIL,
            given_name='Jo',
            family_name='Smith',
            role=Role.STATE_STAFF,
            state_code='KS',
            is_active=True,
            grants=[Permission.READ_PRIVATE, Permission.WRITE],
        )
    )

    email: str
    given_name: str | None
    family_name: str | None
    role: str
    state_code: str | None
    is_active: bool
    grants: list[str]


_CREATE = (
    'Creates the account and emails the person an invitation with a temporary password. At '
    'their first sign-in they choose a password and set up an authenticator app. '
    '`409 USER_EXISTS` when any account already has the email.'
)
_PERMIT = "Replaces the user's grants in this state. The change applies from their next request."
_DEACTIVATE = (
    'Refuses every request the user makes from now on. Deactivating an inactive user changes '
    'nothing.'
)
_RESEND = (
    'Emails the person a new invitation with a new temporary password, for when the first one '
    'expired or was lost. Once the person has signed in, nothing is sent. '
    '`409 USER_INACTIVE` when the account is deactivated.'
)
_RESET = (
    "Removes the user's authenticator app, so at their next sign-in they set up a new one. Check "
    "the person's identity some other way before calling this."
)

Session = Annotated[AsyncSession, Depends(get_db_session)]
Context = Annotated[ChangeContext, Depends(get_change_context)]
StateAdmin = Annotated[User, require(Permission.ADMIN, state_param='state_code')]
CompactAdmin = Annotated[User, require(Permission.COMPACT_ADMIN)]
SystemAdmin = Annotated[User, require(Permission.SYSTEM_ADMIN)]


@states.post('', status_code=201, name="Create a state's staff member", description=_CREATE)
async def create_state_staff(
    state_code: StateCodeInPath,
    body: NewStateStaff,
    _caller: StateAdmin,
    ctx: Context,
    session: Session,
) -> Data[StaffOut]:
    """A state administrator adds staff to their own state."""
    return Data(data=await _create(session, ctx, body, Role(body.role), state_code.upper()))


@states.put('/permissions', name="Change a state's staff member's grants", description=_PERMIT)
async def permit_state_staff(
    state_code: StateCodeInPath, body: Grants, _caller: StateAdmin, ctx: Context, session: Session
) -> Data[StaffOut]:
    """Change what one of the state's staff may do there."""
    user = await _state_staff(session, body.email, state_code)
    return Data(data=await _permit(session, ctx, user, state_code.upper(), body.grants))


@states.post('/deactivate', name="Deactivate a state's staff member", description=_DEACTIVATE)
async def deactivate_state_staff(
    state_code: StateCodeInPath, body: StaffRef, _caller: StateAdmin, ctx: Context, session: Session
) -> Data[StaffOut]:
    """Stop one of the state's staff using the system."""
    user = await _state_staff(session, body.email, state_code)
    return Data(data=await _deactivate(session, ctx, user, state_code.upper()))


@states.post(
    '/resend-invite', name="Resend a state's staff member's invitation", description=_RESEND
)
async def resend_state_staff_invite(
    state_code: StateCodeInPath, body: StaffRef, _caller: StateAdmin, ctx: Context, session: Session
) -> Data[StaffOut]:
    """Send one of the state's staff their invitation again."""
    user = await _state_staff(session, body.email, state_code)
    return Data(data=await _resend_invite(session, ctx, user, state_code.upper()))


@states.post('/reset-mfa', name="Reset a state's staff member's authenticator", description=_RESET)
async def reset_state_staff_mfa(
    state_code: StateCodeInPath, body: StaffRef, _caller: StateAdmin, ctx: Context, session: Session
) -> Data[StaffOut]:
    """Let one of the state's staff set up a new authenticator app."""
    user = await _state_staff(session, body.email, state_code)
    return Data(data=await _reset_mfa(session, ctx, user, state_code.upper()))


@commission.post('', status_code=201, name="Create any state's staff member", description=_CREATE)
async def create_any_state_staff(
    state_code: StateCodeInPath,
    body: NewStateStaff,
    _caller: CompactAdmin,
    ctx: Context,
    session: Session,
) -> Data[StaffOut]:
    """The Commission adds staff to any state, such as a state's first administrator."""
    state = await _state(session, state_code)
    return Data(data=await _create(session, ctx, body, Role(body.role), state.code))


@commission.put(
    '/permissions', name="Change any state's staff member's grants", description=_PERMIT
)
async def permit_any_state_staff(
    state_code: StateCodeInPath, body: Grants, _caller: CompactAdmin, ctx: Context, session: Session
) -> Data[StaffOut]:
    """Change what a state's staff member may do in that state."""
    user = await _state_staff(session, body.email, state_code)
    return Data(data=await _permit(session, ctx, user, state_code.upper(), body.grants))


@commission.post('/deactivate', name="Deactivate any state's staff member", description=_DEACTIVATE)
async def deactivate_any_state_staff(
    state_code: StateCodeInPath,
    body: StaffRef,
    _caller: CompactAdmin,
    ctx: Context,
    session: Session,
) -> Data[StaffOut]:
    """Stop a state's staff member using the system."""
    user = await _state_staff(session, body.email, state_code)
    return Data(data=await _deactivate(session, ctx, user, state_code.upper()))


@commission.post(
    '/resend-invite', name="Resend any state's staff member's invitation", description=_RESEND
)
async def resend_any_state_staff_invite(
    state_code: StateCodeInPath,
    body: StaffRef,
    _caller: CompactAdmin,
    ctx: Context,
    session: Session,
) -> Data[StaffOut]:
    """Send a state's staff member their invitation again."""
    user = await _state_staff(session, body.email, state_code)
    return Data(data=await _resend_invite(session, ctx, user, state_code.upper()))


@commission.post(
    '/reset-mfa', name="Reset any state's staff member's authenticator", description=_RESET
)
async def reset_any_state_staff_mfa(
    state_code: StateCodeInPath,
    body: StaffRef,
    _caller: CompactAdmin,
    ctx: Context,
    session: Session,
) -> Data[StaffOut]:
    """Let a state's staff member set up a new authenticator app."""
    user = await _state_staff(session, body.email, state_code)
    return Data(data=await _reset_mfa(session, ctx, user, state_code.upper()))


@commission_users.post(
    '/reset-mfa',
    name="Reset any user's authenticator",
    description=(
        f'{_RESET} Any PA, or any state or Commission staff member, but not the system operator. '
        'A PA has no state and no grants.'
    ),
)
async def reset_any_staff_mfa(
    body: StaffRef, _caller: CompactAdmin, ctx: Context, session: Session
) -> Data[StaffOut]:
    """Let any PA or staff member set up a new authenticator app, when their state is not known."""
    user = _found(await users.find_staff(session, body.email, roles=_RESETTABLE_ROLES))
    key = user.state_code or COMMISSION_KEY
    return Data(data=await _reset_mfa(session, ctx, user, key))


@admin.post('', status_code=201, name='Create a Commission staff member', description=_CREATE)
async def create_commission_staff(
    body: NewCommissionStaff, _caller: SystemAdmin, ctx: Context, session: Session
) -> Data[StaffOut]:
    """The system operator adds a ``compact_admin``."""
    return Data(data=await _create(session, ctx, body, Role.COMPACT_ADMIN, None))


@admin.put('/permissions', name="Change a Commission staff member's grants", description=_PERMIT)
async def permit_commission_staff(
    body: Grants, _caller: SystemAdmin, ctx: Context, session: Session
) -> Data[StaffOut]:
    """Grant or remove ``read_ssn`` for a ``compact_admin``."""
    user = await _commission_staff(session, body.email)
    return Data(data=await _permit(session, ctx, user, COMMISSION_KEY, body.grants))


@admin.post('/deactivate', name='Deactivate a Commission staff member', description=_DEACTIVATE)
async def deactivate_commission_staff(
    body: StaffRef, _caller: SystemAdmin, ctx: Context, session: Session
) -> Data[StaffOut]:
    """Stop a ``compact_admin`` using the system."""
    user = await _commission_staff(session, body.email)
    return Data(data=await _deactivate(session, ctx, user, COMMISSION_KEY))


@admin.post(
    '/resend-invite', name="Resend a Commission staff member's invitation", description=_RESEND
)
async def resend_commission_staff_invite(
    body: StaffRef, _caller: SystemAdmin, ctx: Context, session: Session
) -> Data[StaffOut]:
    """Send a ``compact_admin`` their invitation again."""
    user = await _commission_staff(session, body.email)
    return Data(data=await _resend_invite(session, ctx, user, COMMISSION_KEY))


async def _create(
    session: AsyncSession,
    ctx: ChangeContext,
    body: NewCommissionStaff,
    role: Role,
    state_code: str | None,
) -> StaffOut:
    grants = _checked(role, body.grants)
    if await users.email_taken(session, body.email):
        raise AppError(409, ErrorCode.UserExists, ['An account with this email already exists'])
    key = state_code or COMMISSION_KEY
    user = await users.create_user(
        session,
        ctx,
        email=body.email,
        given_name=body.given_name,
        family_name=body.family_name,
        role=role,
        state_code=state_code,
        permissions={key: grants},
    )
    after = {'role': role.value, 'state_code': state_code, 'permissions': user.permissions}
    await write_audit_entry(session, ctx, 'user.created', user, after=after)
    await emit_event(session, ctx, EventType.USER_INVITED, user)
    await session.commit()
    return _out(user, key)


async def _permit(
    session: AsyncSession, ctx: ChangeContext, user: User, key: str, requested: list[Permission]
) -> StaffOut:
    grants = _checked(Role(user.role), requested)
    before = user.permissions.get(key, [])
    if sorted(before) != grants:
        users.set_grants(ctx, user, key, grants)
        await write_audit_entry(
            session,
            ctx,
            'user.permissions_changed',
            user,
            before={key: before},
            after={key: grants},
        )
        await session.commit()
    return _out(user, key)


async def _deactivate(session: AsyncSession, ctx: ChangeContext, user: User, key: str) -> StaffOut:
    if user.is_active:
        users.deactivate(ctx, user)
        await write_audit_entry(
            session,
            ctx,
            'user.deactivated',
            user,
            before={'is_active': True},
            after={'is_active': False},
        )
        await session.commit()
    return _out(user, key)


async def _resend_invite(
    session: AsyncSession, ctx: ChangeContext, user: User, key: str
) -> StaffOut:
    if not user.is_active:
        raise AppError(409, ErrorCode.UserInactive, ['The account is deactivated'])
    await write_audit_entry(session, ctx, 'user.invite_resent', user)
    await emit_event(session, ctx, EventType.USER_INVITED, user)
    await session.commit()
    return _out(user, key)


async def _reset_mfa(session: AsyncSession, ctx: ChangeContext, user: User, key: str) -> StaffOut:
    await write_audit_entry(session, ctx, 'user.mfa_reset', user)
    await emit_event(session, ctx, EventType.USER_MFA_RESET, user)
    await session.commit()
    return _out(user, key)


def _checked(role: Role, grants: list[Permission]) -> list[str]:
    """``grants`` sorted without repeats, or ``422`` when the role may not hold one of them."""
    if refused := sorted(set(grants) - GRANTABLE_PERMISSIONS[role]):
        raise AppError(
            422,
            ErrorCode.ValidationError,
            [f'body.grants: a {role} cannot be granted {grant}' for grant in refused],
        )
    return sorted({grant.value for grant in grants})


async def _state(session: AsyncSession, state_code: str) -> State:
    state = await session.get(State, state_code.upper())
    if state is None:
        raise AppError(404, ErrorCode.NotFound, ['No such state'])
    return state


async def _state_staff(session: AsyncSession, email: str, state_code: str) -> User:
    return _found(await users.find_staff(session, email, roles=_STATE_ROLES, state_code=state_code))


async def _commission_staff(session: AsyncSession, email: str) -> User:
    return _found(await users.find_staff(session, email, roles=(Role.COMPACT_ADMIN,)))


def _found(user: User | None) -> User:
    if user is None:
        raise AppError(404, ErrorCode.NotFound, ['No such staff member'])
    return user


def _out(user: User, key: str) -> StaffOut:
    return StaffOut(
        email=user.email,
        given_name=user.given_name,
        family_name=user.family_name,
        role=user.role,
        state_code=user.state_code,
        is_active=user.is_active,
        grants=user.permissions.get(key, []),
    )
