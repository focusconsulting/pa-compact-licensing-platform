"""Who may call each route (ADR-0009).

Every ``/api`` route declares its access with ``require(...)`` or ``public()``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Any

from fastapi import Depends, Request
from fastapi.dependencies.models import Dependant
from fastapi.routing import RouteContext

from licensing_api.context import get_current_user
from licensing_api.errors import AppError, ErrorCode
from licensing_api.repo.user import User


class Role(StrEnum):
    """A user's role, stored in ``users.role``. Routes check the permissions a role grants, not the role itself."""

    # A PA. Manages their own profile, applications, payments, and privileges.
    LICENSEE = 'licensee'
    # A state licensing board employee, tied to one state. What they may do there comes from
    # their per-state grants.
    STATE_STAFF = 'state_staff'
    # State staff who also manage their own state's users and settings (fees, proofs, contacts).
    STATE_ADMIN = 'state_admin'
    # Commission staff. Read every state, configure the compact, and override a privilege.
    COMPACT_ADMIN = 'compact_admin'
    # System operator: whoever runs the system for the Commission.
    ADMIN = 'admin'


class Permission(StrEnum):
    """What a caller may do: granted by role in every state (``ROLE_PERMISSIONS``), or per state in ``users.permissions``."""

    # Granted by role, in every state.
    # Act on the caller's own practitioner record; the route's query limits it to theirs.
    MANAGE_OWN_RECORD = 'manage_own_record'
    # See the non-private fields of practitioners, licenses, and privileges. Every staff role has it.
    READ_GENERAL = 'read_general'
    # Configure the compact: fees, each state's membership, settings, and going live, report lists,
    # privilege overrides.
    COMPACT_ADMIN = 'compact_admin'
    # Operate the system: the /admin routes. Only the admin role holds it.
    SYSTEM_ADMIN = 'system_admin'
    # Granted per state in users.permissions; READ_PRIVATE also comes with the Commission roles.
    # See private fields: date of birth, address, and the SSN's last four digits.
    READ_PRIVATE = 'read_private'
    # Reveal a full SSN. Every reveal is audited (ADR-0007).
    READ_SSN = 'read_ssn'
    # Change the state's records: licenses, eligibility decisions, privileges, adverse actions.
    WRITE = 'write'
    # Manage the state's staff users, their grants, and the state's settings.
    ADMIN = 'admin'


# What each role may do everywhere. Commission roles can read any state's records but change none,
# since a state's licenses, decisions, privileges, and adverse actions change only through a
# per-state grant (constitution Principle VII). COMPACT_ADMIN still lets them configure any state.
ROLE_PERMISSIONS: Mapping[Role, frozenset[Permission]] = {
    Role.LICENSEE: frozenset({Permission.MANAGE_OWN_RECORD}),
    Role.STATE_STAFF: frozenset({Permission.READ_GENERAL}),
    Role.STATE_ADMIN: frozenset({Permission.READ_GENERAL}),
    Role.COMPACT_ADMIN: frozenset(
        {Permission.READ_GENERAL, Permission.READ_PRIVATE, Permission.COMPACT_ADMIN}
    ),
    Role.ADMIN: frozenset(
        {
            Permission.READ_GENERAL,
            Permission.READ_PRIVATE,
            Permission.COMPACT_ADMIN,
            Permission.SYSTEM_ADMIN,
        }
    ),
}


# The key in users.permissions that holds a Commission user's grants (ADR-0021). The key is
# not a state code, so a grant under it gives no access to any one state's routes.
COMMISSION_KEY = '*'

_STATE_GRANTABLE_PERMISSIONS = frozenset(
    {Permission.READ_PRIVATE, Permission.READ_SSN, Permission.WRITE, Permission.ADMIN}
)

# What each role may be granted: staff per state, a compact_admin under COMMISSION_KEY. Any other
# grant matches nothing, so a bad value in users.permissions denies rather than escalates.
GRANTABLE_PERMISSIONS: Mapping[Role, frozenset[Permission]] = {
    Role.LICENSEE: frozenset(),
    Role.STATE_STAFF: _STATE_GRANTABLE_PERMISSIONS,
    Role.STATE_ADMIN: _STATE_GRANTABLE_PERMISSIONS,
    Role.COMPACT_ADMIN: frozenset({Permission.READ_SSN}),
    Role.ADMIN: frozenset(),
}


@dataclass(frozen=True)
class RouteAccess:
    """What a route requires of its caller. ``signed_in`` is False for a public route;
    ``state_param`` names the path parameter that holds the state code.
    """

    signed_in: bool
    permission: Permission | None = None
    state_param: str | None = None


# The attribute that marks a dependency as a route's access declaration, for get_route_access().
_ROUTE_ACCESS_ATTRIBUTE = '__route_access__'


def get_held_permissions(user: User, state_code: str | None) -> frozenset[str]:
    """Return every permission ``user`` holds in ``state_code``: their role's permissions plus their grants in that state.

    When ``state_code`` is None, the grants are the ones held under ``COMMISSION_KEY``.
    """
    key = COMMISSION_KEY if state_code is None else state_code.upper()
    return ROLE_PERMISSIONS[Role(user.role)] | _get_granted_permissions(user, key)


def has_standing_in_state(user: User, state_code: str) -> bool:
    """Return whether ``user`` may act in ``state_code``: it is the state they work for, or they hold a grant there (ADR-0021)."""
    state_code = state_code.upper()
    if state_code == COMMISSION_KEY:
        return False
    return state_code == user.state_code or bool(_get_granted_permissions(user, state_code))


def _get_granted_permissions(user: User, key: str) -> frozenset[Permission]:
    """Return the permissions ``user`` was granted under ``key`` in ``users.permissions``, less any their role may not be granted.

    State staff hold grants under state codes. Commission users, who have no state, hold
    theirs under ``COMMISSION_KEY``.
    """
    if (key == COMMISSION_KEY) != (user.state_code is None):
        return frozenset()
    return GRANTABLE_PERMISSIONS[Role(user.role)] & frozenset(user.permissions.get(key, []))


def require(permission: Permission | None = None, *, state_param: str | None = None) -> Any:
    """Build the FastAPI dependency that lets a route be called only by an active user who holds ``permission``.

    The dependency gives the route the caller's ``User``, and answers 403 to anyone else.
    The permission is checked in one state: the state in the path parameter named
    ``state_param``, where the caller must also work or hold a grant, or else the caller's own
    ``state_code``. With no ``permission``, any active user passes. This decides only whether
    the caller may use the route; the route's own query decides which rows they see
    (constitution Principle II).
    """
    access = RouteAccess(signed_in=True, permission=permission, state_param=state_param)

    async def check_caller_access(
        request: Request, user: Annotated[User, Depends(get_current_user)]
    ) -> User:
        if state_param is None:
            state = user.state_code
        else:
            state = request.path_params[state_param]
            if not has_standing_in_state(user, state):
                raise AppError(403, ErrorCode.Forbidden, [f'You have no access to {state}'])
        if permission is not None and permission not in get_held_permissions(user, state):
            raise AppError(403, ErrorCode.Forbidden, [f'You need the {permission} permission'])
        return user

    setattr(check_caller_access, _ROUTE_ACCESS_ATTRIBUTE, access)
    return Depends(check_caller_access)


async def _allow_anyone() -> None:
    return None


setattr(_allow_anyone, _ROUTE_ACCESS_ATTRIBUTE, RouteAccess(signed_in=False))


def public() -> Any:
    """Build the FastAPI dependency that marks a route as open to anyone, signed in or not."""
    return Depends(_allow_anyone)


def get_route_access(route: RouteContext) -> RouteAccess | None:
    """Return the ``RouteAccess`` that ``require`` or ``public`` attached to ``route``, or None when the route used neither."""
    return _find_route_access(route.dependant)


def _find_route_access(dependant: Dependant) -> RouteAccess | None:
    for dependency in dependant.dependencies:
        access = getattr(dependency.call, _ROUTE_ACCESS_ATTRIBUTE, None)
        if isinstance(access, RouteAccess):
            return access
        found = _find_route_access(dependency)
        if found is not None:
            return found
    return None
