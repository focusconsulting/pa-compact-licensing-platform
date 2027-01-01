"""Who is making a change and in which request (ADR-0009).

Every function that writes to the database takes a ``ChangeContext``, so each write records
its user and request ID.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.auth import AuthClaims, get_auth_claims
from licensing_api.config import UserPool
from licensing_api.dependencies import get_db_session
from licensing_api.errors import AppError, ErrorCode
from licensing_api.practitioners import register_practitioner
from licensing_api.repo.user import (
    SYSTEM_USER_EMAIL,
    Role,
    User,
    get_user_by_email,
    get_user_by_public_id,
)


@dataclass(frozen=True)
class ChangeContext:
    """The user making a change and the ID of the request they made it in.

    ``user_id`` is the ``users.id`` written to the ``created_by`` and ``updated_by`` columns,
    history rows, events, and the audit log.
    """

    user_id: int
    request_id: str | None


async def get_current_user(
    request: Request,
    claims: Annotated[AuthClaims, Depends(get_auth_claims)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> User:
    """Return the active user the request's token belongs to (ADR-0009).

    A FastAPI dependency. Raises a 403 ``AppError`` when no user matches the token or the user
    is inactive.

    ``sub`` is the ID Cognito gives each account, which the ``users`` table stores as
    ``public_id``. A user row can exist before its owner has signed in: staff are created by
    email, with no ``sub``. On their first sign-in the token's email finds that row, and the
    token's ``sub`` is saved on it. A row is matched by email only while it has no ``sub``: a
    row that already has a different ``sub`` belongs to a different Cognito account with the
    same email, so the caller is refused.

    The pool that issued the token limits the role: a PA-pool account is always a PA, and a
    staff-pool account never is. A PA signing in for the first time with no row gets one. A
    token whose pool does not match the user's role is refused as if no user matched, so the
    answer does not say the email has an account in the other pool.
    FastAPI runs this once per request, however many dependencies ask for it.
    """
    user = await get_user_by_public_id(session, claims.sub)
    if user is None:
        user = await _link_or_register_user_on_first_sign_in(request, claims, session)
    if not _role_matches_pool(user, claims.pool):
        raise _build_user_not_found_error()
    if not user.is_active:
        raise AppError(403, ErrorCode.UserInactive, ['User is inactive'])
    return user


async def _link_or_register_user_on_first_sign_in(
    request: Request, claims: AuthClaims, session: AsyncSession
) -> User:
    """Return the user for a token whose ``sub`` is not on any user yet.

    A user with the token's email and no ``sub`` gets the token's ``sub``, and the change is
    committed. With no such user, a token from the PA pool registers a new PA. Raises a 403
    ``AppError`` when the email's user already has a ``sub`` or a role the pool does not allow,
    or when a staff-pool token matches no user.
    """
    user = await get_user_by_email(session, claims.email)
    if user is None and claims.pool is UserPool.PA:
        ctx = await get_system_context(session, get_request_id(request))
        return await register_practitioner(session, ctx, claims)
    if user is None or user.public_id is not None or not _role_matches_pool(user, claims.pool):
        raise _build_user_not_found_error()
    if user.is_active:
        user.public_id = claims.sub
        await session.commit()
    return user


def _role_matches_pool(user: User, pool: UserPool) -> bool:
    """Return whether ``user`` is a PA and ``pool`` the PA pool, or ``user`` is staff and ``pool`` the staff pool."""
    return (user.role == Role.LICENSEE) == (pool is UserPool.PA)


def _build_user_not_found_error() -> AppError:
    """Build the 403 that answers a token no user matches."""
    return AppError(403, ErrorCode.UserNotFound, ['User not found'])


async def get_change_context(
    request: Request, user: Annotated[User, Depends(get_current_user)]
) -> ChangeContext:
    """Return the ``ChangeContext`` for writes this request's caller makes. A FastAPI dependency."""
    return ChangeContext(user_id=user.id, request_id=get_request_id(request))


async def get_system_context(session: AsyncSession, request_id: str | None = None) -> ChangeContext:
    """Return the ``ChangeContext`` for writes the Worker and jobs make, which are recorded as made by the system user (ADR-0005)."""
    statement = select(col(User.id)).where(col(User.email) == SYSTEM_USER_EMAIL)
    return ChangeContext(user_id=(await session.scalars(statement)).one(), request_id=request_id)


def get_request_id(request: Request) -> str | None:
    """Return the ID ``RequestIdMiddleware`` gave this request, or None when the middleware did not run."""
    return getattr(request.state, 'request_id', None)
