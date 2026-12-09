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
    # Configure the compact: fees, which states are live, report lists, privilege overrides.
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


# What each role may do everywhere. Commission roles can read any state's records but write none
# (constitution Principle VII); a state's writes come only from a per-state grant.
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

    A grant naming no ``Permission`` matches nothing, so a bad value in ``users.permissions`` denies.
    """
    granted = user.permissions.get(state_code.upper(), []) if state_code else []
    return ROLE_PERMISSIONS[Role(user.role)] | frozenset(granted)


def require(permission: Permission | None = None, *, state_param: str | None = None) -> Any:
    """Build the FastAPI dependency that lets a route be called only by an active user who holds ``permission``.

    The dependency gives the route the caller's ``User``, and answers 403 to anyone else.
    The permission is checked in one state: the state in the path parameter named
    ``state_param``, or else the caller's own ``state_code``. With no ``permission``, any
    active user passes. This decides only whether the caller may use the route; the route's
    own query decides which rows they see (constitution Principle II).
    """
    access = RouteAccess(signed_in=True, permission=permission, state_param=state_param)

    async def check_caller_access(
        request: Request, user: Annotated[User, Depends(get_current_user)]
    ) -> User:
        if permission is None:
            return user
        state = request.path_params.get(state_param) if state_param else user.state_code
        if permission not in get_held_permissions(user, state):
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
