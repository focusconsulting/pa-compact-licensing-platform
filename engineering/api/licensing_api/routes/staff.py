"""Staff accounts: create them, change what they may do in a state, deactivate them, send their
invitation again, and reset their authenticator app. The Commission also resets a PA's.

A state's administrators manage their own state's staff, under ``/states/{state_code}/staff``
(Rule 4 §4.6(a): a state's access is to its own records). The Commission manages any state's
staff under ``/commission``, and the system operator manages Commission accounts under
``/admin/staff``. The three sets are separate routes, not one set that checks the caller, so that
each route declares the one permission it needs. A user outside the route's scope is ``404``,
whatever the reason.

A route names the user by the email in its body, not by an ID in its path. An email is how the
caller knows the person, and in the body it stays out of URLs and request logs.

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

_EXAMPLE_STAFF_EMAIL = 'jo.smith@ks.example.gov'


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
            email=_EXAMPLE_STAFF_EMAIL,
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
        extra='forbid',
        json_schema_extra=example(email=_EXAMPLE_STAFF_EMAIL, grants=[Permission.READ_PRIVATE]),
    )

    email: Email
    grants: list[Permission]


class StaffRef(BaseModel):
    """The staff member to act on. Emails go in the body, so they stay out of URLs and logs."""

    model_config = ConfigDict(extra='forbid', json_schema_extra=example(email=_EXAMPLE_STAFF_EMAIL))

    email: Email


class StaffOut(BaseModel):
    """A staff account. ``grants`` are those held in the route's state, or under ``*``."""

    model_config = ConfigDict(
        json_schema_extra=example(
            email=_EXAMPLE_STAFF_EMAIL,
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


_CREATE_DESCRIPTION = (
    'Creates the account and emails the person an invitation with a temporary password. At '
    'their first sign-in they choose a password and set up an authenticator app. '
    '`409 USER_EXISTS` when any account already has the email.'
)
_REPLACE_GRANTS_DESCRIPTION = (
    "Replaces the user's grants in this state. The change applies from their next request."
)
_DEACTIVATE_DESCRIPTION = (
    'Refuses every request the user makes from now on. Deactivating an inactive user changes '
    'nothing.'
)
_RESEND_INVITATION_DESCRIPTION = (
    'Emails the person a new invitation with a new temporary password, for when the first one '
    'expired or was lost. Once the person has signed in, nothing is sent. '
    '`409 USER_INACTIVE` when the account is deactivated.'
)
_RESET_AUTHENTICATOR_DESCRIPTION = (
    "Removes the user's authenticator app, so at their next sign-in they set up a new one. Check "
    "the person's identity some other way before calling this."
)

Session = Annotated[AsyncSession, Depends(get_db_session)]
CallerChangeContext = Annotated[ChangeContext, Depends(get_change_context)]
StateAdminCaller = Annotated[User, require(Permission.ADMIN, state_param='state_code')]
CompactAdminCaller = Annotated[User, require(Permission.COMPACT_ADMIN)]
SystemAdminCaller = Annotated[User, require(Permission.SYSTEM_ADMIN)]


@states.post(
    '', status_code=201, name="Create a state's staff member", description=_CREATE_DESCRIPTION
)
async def create_state_staff(
    state_code: StateCodeInPath,
    body: NewStateStaff,
    _caller: StateAdminCaller,
    ctx: CallerChangeContext,
    session: Session,
) -> Data[StaffOut]:
    """Create a staff account in the caller's own state and return it."""
    return Data(
        data=await _create_staff_account_and_invite(
            session, ctx, body, Role(body.role), state_code.upper()
        )
    )


@states.put(
    '/permissions',
    name="Change a state's staff member's grants",
    description=_REPLACE_GRANTS_DESCRIPTION,
)
async def replace_state_staff_grants(
    state_code: StateCodeInPath,
    body: Grants,
    _caller: StateAdminCaller,
    ctx: CallerChangeContext,
    session: Session,
) -> Data[StaffOut]:
    """Replace the grants one of the state's staff holds in the state, and return the account."""
    user = await _get_state_staff_or_404(session, body.email, state_code)
    return Data(
        data=await _replace_staff_grants(session, ctx, user, state_code.upper(), body.grants)
    )


@states.post(
    '/deactivate', name="Deactivate a state's staff member", description=_DEACTIVATE_DESCRIPTION
)
async def deactivate_state_staff(
    state_code: StateCodeInPath,
    body: StaffRef,
    _caller: StateAdminCaller,
    ctx: CallerChangeContext,
    session: Session,
) -> Data[StaffOut]:
    """Deactivate one of the state's staff, so the API refuses their requests, and return the account."""
    user = await _get_state_staff_or_404(session, body.email, state_code)
    return Data(data=await _deactivate_staff_account(session, ctx, user, state_code.upper()))


@states.post(
    '/resend-invite',
    name="Resend a state's staff member's invitation",
    description=_RESEND_INVITATION_DESCRIPTION,
)
async def resend_state_staff_invite(
    state_code: StateCodeInPath,
    body: StaffRef,
    _caller: StateAdminCaller,
    ctx: CallerChangeContext,
    session: Session,
) -> Data[StaffOut]:
    """Send one of the state's staff their invitation again, and return the account."""
    user = await _get_state_staff_or_404(session, body.email, state_code)
    return Data(data=await _resend_staff_invitation(session, ctx, user, state_code.upper()))


@states.post(
    '/reset-mfa',
    name="Reset a state's staff member's authenticator",
    description=_RESET_AUTHENTICATOR_DESCRIPTION,
)
async def reset_state_staff_mfa(
    state_code: StateCodeInPath,
    body: StaffRef,
    _caller: StateAdminCaller,
    ctx: CallerChangeContext,
    session: Session,
) -> Data[StaffOut]:
    """Remove the authenticator app of one of the state's staff, so they set up a new one, and return the account."""
    user = await _get_state_staff_or_404(session, body.email, state_code)
    return Data(data=await _reset_user_authenticator(session, ctx, user, state_code.upper()))


@commission.post(
    '', status_code=201, name="Create any state's staff member", description=_CREATE_DESCRIPTION
)
async def create_any_state_staff(
    state_code: StateCodeInPath,
    body: NewStateStaff,
    _caller: CompactAdminCaller,
    ctx: CallerChangeContext,
    session: Session,
) -> Data[StaffOut]:
    """Create a staff account in any state, such as a state's first administrator, and return it."""
    state = await _get_state_or_404(session, state_code)
    return Data(
        data=await _create_staff_account_and_invite(session, ctx, body, Role(body.role), state.code)
    )


@commission.put(
    '/permissions',
    name="Change any state's staff member's grants",
    description=_REPLACE_GRANTS_DESCRIPTION,
)
async def replace_any_state_staff_grants(
    state_code: StateCodeInPath,
    body: Grants,
    _caller: CompactAdminCaller,
    ctx: CallerChangeContext,
    session: Session,
) -> Data[StaffOut]:
    """Replace the grants a state's staff member holds in that state, and return the account."""
    user = await _get_state_staff_or_404(session, body.email, state_code)
    return Data(
        data=await _replace_staff_grants(session, ctx, user, state_code.upper(), body.grants)
    )


@commission.post(
    '/deactivate', name="Deactivate any state's staff member", description=_DEACTIVATE_DESCRIPTION
)
async def deactivate_any_state_staff(
    state_code: StateCodeInPath,
    body: StaffRef,
    _caller: CompactAdminCaller,
    ctx: CallerChangeContext,
    session: Session,
) -> Data[StaffOut]:
    """Deactivate a state's staff member, so the API refuses their requests, and return the account."""
    user = await _get_state_staff_or_404(session, body.email, state_code)
    return Data(data=await _deactivate_staff_account(session, ctx, user, state_code.upper()))


@commission.post(
    '/resend-invite',
    name="Resend any state's staff member's invitation",
    description=_RESEND_INVITATION_DESCRIPTION,
)
async def resend_any_state_staff_invite(
    state_code: StateCodeInPath,
    body: StaffRef,
    _caller: CompactAdminCaller,
    ctx: CallerChangeContext,
    session: Session,
) -> Data[StaffOut]:
    """Send a state's staff member their invitation again, and return the account."""
    user = await _get_state_staff_or_404(session, body.email, state_code)
    return Data(data=await _resend_staff_invitation(session, ctx, user, state_code.upper()))


@commission.post(
    '/reset-mfa',
    name="Reset any state's staff member's authenticator",
    description=_RESET_AUTHENTICATOR_DESCRIPTION,
)
async def reset_any_state_staff_mfa(
    state_code: StateCodeInPath,
    body: StaffRef,
    _caller: CompactAdminCaller,
    ctx: CallerChangeContext,
    session: Session,
) -> Data[StaffOut]:
    """Remove a state's staff member's authenticator app, so they set up a new one, and return the account."""
    user = await _get_state_staff_or_404(session, body.email, state_code)
    return Data(data=await _reset_user_authenticator(session, ctx, user, state_code.upper()))


@commission_users.post(
    '/reset-mfa',
    name="Reset any user's authenticator",
    description=(
        f'{_RESET_AUTHENTICATOR_DESCRIPTION} Any PA, or any state or Commission staff member, but not the system operator. '
        'A PA has no state and no grants.'
    ),
)
async def reset_any_user_mfa(
    body: StaffRef, _caller: CompactAdminCaller, ctx: CallerChangeContext, session: Session
) -> Data[StaffOut]:
    """Remove the authenticator app of any PA or staff member, found by email alone, and return the account.

    The Commission uses this when it does not know which state the person belongs to.
    """
    user = _require_user_was_found(
        await users.find_staff(session, body.email, roles=_RESETTABLE_ROLES)
    )
    grants_key = user.state_code or COMMISSION_KEY
    return Data(data=await _reset_user_authenticator(session, ctx, user, grants_key))


@admin.post(
    '', status_code=201, name='Create a Commission staff member', description=_CREATE_DESCRIPTION
)
async def create_commission_staff(
    body: NewCommissionStaff, _caller: SystemAdminCaller, ctx: CallerChangeContext, session: Session
) -> Data[StaffOut]:
    """Create a Commission staff account (``compact_admin``) and return it."""
    return Data(
        data=await _create_staff_account_and_invite(session, ctx, body, Role.COMPACT_ADMIN, None)
    )


@admin.put(
    '/permissions',
    name="Change a Commission staff member's grants",
    description=_REPLACE_GRANTS_DESCRIPTION,
)
async def replace_commission_staff_grants(
    body: Grants, _caller: SystemAdminCaller, ctx: CallerChangeContext, session: Session
) -> Data[StaffOut]:
    """Replace a Commission staff member's grants, and return the account. ``read_ssn`` is the only grant they can hold."""
    user = await _get_commission_staff_or_404(session, body.email)
    return Data(data=await _replace_staff_grants(session, ctx, user, COMMISSION_KEY, body.grants))


@admin.post(
    '/deactivate', name='Deactivate a Commission staff member', description=_DEACTIVATE_DESCRIPTION
)
async def deactivate_commission_staff(
    body: StaffRef, _caller: SystemAdminCaller, ctx: CallerChangeContext, session: Session
) -> Data[StaffOut]:
    """Deactivate a Commission staff member, so the API refuses their requests, and return the account."""
    user = await _get_commission_staff_or_404(session, body.email)
    return Data(data=await _deactivate_staff_account(session, ctx, user, COMMISSION_KEY))


@admin.post(
    '/resend-invite',
    name="Resend a Commission staff member's invitation",
    description=_RESEND_INVITATION_DESCRIPTION,
)
async def resend_commission_staff_invite(
    body: StaffRef, _caller: SystemAdminCaller, ctx: CallerChangeContext, session: Session
) -> Data[StaffOut]:
    """Send a Commission staff member their invitation again, and return the account."""
    user = await _get_commission_staff_or_404(session, body.email)
    return Data(data=await _resend_staff_invitation(session, ctx, user, COMMISSION_KEY))


async def _create_staff_account_and_invite(
    session: AsyncSession,
    ctx: ChangeContext,
    body: NewCommissionStaff,
    role: Role,
    state_code: str | None,
) -> StaffOut:
    """Create the account in ``body`` with ``role``, write its audit entry, and emit the event that sends the invitation.

    ``state_code`` is the state the person works for, or None for Commission staff. Raises
    ``422`` for a grant the role may not hold and ``409`` when any account has the email.
    """
    grants = _require_grants_the_role_may_hold(role, body.grants)
    if await users.is_email_taken(session, body.email):
        raise AppError(409, ErrorCode.UserExists, ['An account with this email already exists'])
    grants_key = state_code or COMMISSION_KEY
    user = await users.create_user(
        session,
        ctx,
        email=body.email,
        given_name=body.given_name,
        family_name=body.family_name,
        role=role,
        state_code=state_code,
        permissions={grants_key: grants},
    )
    after = {'role': role.value, 'state_code': state_code, 'permissions': user.permissions}
    await write_audit_entry(session, ctx, 'user.created', user, after=after)
    await emit_event(session, ctx, EventType.USER_INVITED, user)
    await session.commit()
    return _build_staff_response(user, grants_key)


async def _replace_staff_grants(
    session: AsyncSession,
    ctx: ChangeContext,
    user: User,
    grants_key: str,
    requested: list[Permission],
) -> StaffOut:
    """Make ``requested`` the grants ``user`` holds under ``grants_key``, with an audit entry, and return the account.

    ``grants_key`` is a state code, or ``COMMISSION_KEY`` for Commission staff. Grants
    that match the stored ones change nothing. Raises ``422`` for a grant the role may not hold.
    """
    grants = _require_grants_the_role_may_hold(Role(user.role), requested)
    before = user.permissions.get(grants_key, [])
    if sorted(before) != grants:
        users.set_grants(ctx, user, grants_key, grants)
        await write_audit_entry(
            session,
            ctx,
            'user.permissions_changed',
            user,
            before={grants_key: before},
            after={grants_key: grants},
        )
        await session.commit()
    return _build_staff_response(user, grants_key)


async def _deactivate_staff_account(
    session: AsyncSession, ctx: ChangeContext, user: User, grants_key: str
) -> StaffOut:
    """Deactivate ``user`` with an audit entry, and return the account with its grants under ``grants_key``.

    A user who is already inactive is returned unchanged.
    """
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
    return _build_staff_response(user, grants_key)


async def _resend_staff_invitation(
    session: AsyncSession, ctx: ChangeContext, user: User, grants_key: str
) -> StaffOut:
    """Write an audit entry and emit the event that sends ``user`` a new invitation, and return the account.

    Raises ``409`` for a deactivated user.
    """
    if not user.is_active:
        raise AppError(409, ErrorCode.UserInactive, ['The account is deactivated'])
    await write_audit_entry(session, ctx, 'user.invite_resent', user)
    await emit_event(session, ctx, EventType.USER_INVITED, user)
    await session.commit()
    return _build_staff_response(user, grants_key)


async def _reset_user_authenticator(
    session: AsyncSession, ctx: ChangeContext, user: User, grants_key: str
) -> StaffOut:
    """Write an audit entry and emit the event that removes ``user``'s authenticator app, and return the account."""
    await write_audit_entry(session, ctx, 'user.mfa_reset', user)
    await emit_event(session, ctx, EventType.USER_MFA_RESET, user)
    await session.commit()
    return _build_staff_response(user, grants_key)


def _require_grants_the_role_may_hold(role: Role, grants: list[Permission]) -> list[str]:
    """Return ``grants`` sorted and without repeats. Raises ``422`` when ``role`` may not hold one of them."""
    if refused := sorted(set(grants) - GRANTABLE_PERMISSIONS[role]):
        raise AppError(
            422,
            ErrorCode.ValidationError,
            [f'body.grants: a {role} cannot be granted {grant}' for grant in refused],
        )
    return sorted({grant.value for grant in grants})


async def _get_state_or_404(session: AsyncSession, state_code: str) -> State:
    """Return the state with ``state_code``, member or not. Raises ``404`` when there is none."""
    state = await session.get(State, state_code.upper())
    if state is None:
        raise AppError(404, ErrorCode.NotFound, ['No such state'])
    return state


async def _get_state_staff_or_404(session: AsyncSession, email: str, state_code: str) -> User:
    """Return the staff member or administrator of ``state_code`` with ``email``. Raises ``404`` when there is none."""
    user = await users.find_staff(session, email, roles=_STATE_ROLES, state_code=state_code)
    return _require_user_was_found(user)


async def _get_commission_staff_or_404(session: AsyncSession, email: str) -> User:
    """Return the Commission staff member with ``email``. Raises ``404`` when there is none."""
    user = await users.find_staff(session, email, roles=(Role.COMPACT_ADMIN,))
    return _require_user_was_found(user)


def _require_user_was_found(user: User | None) -> User:
    """Return ``user``. Raises ``404`` when the lookup found no one, which ``None`` means."""
    if user is None:
        raise AppError(404, ErrorCode.NotFound, ['No such staff member'])
    return user


def _build_staff_response(user: User, grants_key: str) -> StaffOut:
    """Build the response for ``user``, with only the grants they hold under ``grants_key``."""
    return StaffOut(
        email=user.email,
        given_name=user.given_name,
        family_name=user.family_name,
        role=user.role,
        state_code=user.state_code,
        is_active=user.is_active,
        grants=user.permissions.get(grants_key, []),
    )
