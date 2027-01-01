from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import Column, ForeignKey, String, func, select, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import Field, SQLModel, col

from licensing_api.repo.audit_log import write_audit_entry
from licensing_api.repo.base import TimestampTZ, utc_now
from licensing_api.repo.domain_event import EventType, emit_event

if TYPE_CHECKING:
    # Annotations only: licensing_api.context imports this module, so a runtime import would be circular.
    from licensing_api.context import ChangeContext

SYSTEM_USER_EMAIL = 'system@pa-compact.invalid'


class Role(StrEnum):
    """A user's role, stored in ``users.role``. Routes check the permissions a role grants, not the role itself."""

    # A PA. Manages their own profile, applications, payments, and privileges.
    LICENSEE = 'licensee'
    # A state licensing board employee, tied to one state. What they may do there comes from
    # their per-state grants.
    STATE_STAFF = 'state_staff'
    # State staff who also manage their own state's users and settings (fees, proofs, contacts).
    STATE_ADMIN = 'state_admin'
    # Commission staff: everywhere else, "Commission staff" means a user with this role. They read
    # every state, configure the compact, and override a privilege.
    COMPACT_ADMIN = 'compact_admin'
    # The system operator: whoever runs the system for the Commission. Everywhere else, "system
    # operator" means a user with this role, which holds the ``system_admin`` permission.
    ADMIN = 'admin'


class User(SQLModel, table=True):
    """A person who can sign in, or the system user that workers and jobs write as.

    ``permissions`` maps a state code to the permissions held there, for example
    ``{"KS": ["write", "read_private"]}``.
    """

    # SQLModel defines __tablename__ as a declared_attr method; assigning a string is its documented way to name a table.
    __tablename__ = 'users'  # type: ignore[assignment]

    id: int = Field(primary_key=True)
    email: str = Field(index=True, unique=True)
    public_id: UUID | None
    given_name: str | None
    family_name: str | None
    role: str
    # The state a state staff member or state admin works for. None for a PA and for
    # Commission staff, who belong to no one state.
    # The users and states tables each have a foreign key to the other (states.created_by).
    # use_alter leaves this key out of that cycle, so SQLAlchemy can still order inserts.
    state_code: str | None = Field(
        default=None,
        sa_column=Column(
            String(2), ForeignKey('states.code', name='fk_users_state_code', use_alter=True)
        ),
    )
    is_active: bool
    permissions: dict[str, list[str]] = Field(
        default_factory=dict,
        sa_column=Column(JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    )
    created_at: datetime = Field(default_factory=utc_now, sa_type=TimestampTZ)
    created_by: int = Field(foreign_key='users.id')
    updated_at: datetime | None = Field(default=None, nullable=False, sa_type=TimestampTZ)
    updated_by: int | None = Field(default=None, foreign_key='users.id', nullable=False)


async def get_user_by_public_id(session: AsyncSession, public_id: UUID) -> User | None:
    """Return the user whose ``public_id`` (the ID Cognito gave their account) is ``public_id``, or None."""
    statement = select(User).filter_by(public_id=public_id)
    result = await session.execute(statement)
    return result.scalar_one_or_none()


async def get_user_by_email(session: AsyncSession, email: str) -> User | None:
    """Return the user with exactly this ``email``, or None."""
    statement = select(User).filter_by(email=email)
    result = await session.execute(statement)
    return result.scalar_one_or_none()


async def get_user_emails_by_id(session: AsyncSession, user_ids: Iterable[int]) -> dict[int, str]:
    """Return the email of each listed user, keyed by user ID. An ID with no user is left out."""
    statement = select(col(User.id), col(User.email)).where(col(User.id).in_(set(user_ids)))
    return dict((await session.execute(statement)).tuples().all())


async def get_state_staff_user_ids(session: AsyncSession, user_ids: Iterable[int]) -> set[int]:
    """Return the IDs among ``user_ids`` of users who work for a state: state staff and state admins."""
    statement = select(col(User.id)).where(
        col(User.id).in_(set(user_ids)),
        col(User.role).in_([Role.STATE_STAFF, Role.STATE_ADMIN]),
    )
    return set((await session.scalars(statement)).all())


async def is_email_taken(
    session: AsyncSession, email: str, *, except_user_id: int | None = None
) -> bool:
    """Return whether any user, in any role, has ``email``, whatever its letter case.

    ``except_user_id`` leaves that user out, for a user asking whether someone else has it.
    """
    statement = select(col(User.id)).where(func.lower(col(User.email)) == email.lower())
    if except_user_id is not None:
        statement = statement.where(col(User.id) != except_user_id)
    return (await session.execute(statement)).first() is not None


async def find_user_by_email_and_roles(
    session: AsyncSession, email: str, *, roles: Iterable[Role], state_code: str | None = None
) -> User | None:
    """Return the user with ``email`` whose role is one of ``roles``, or None when there is none.

    With ``state_code``, only a user who works for that state is returned. With None, the user's
    state is not checked. A route answers None with ``404``, so a caller learns nothing about a
    user outside their scope.
    """
    statement = select(User).where(
        func.lower(col(User.email)) == email.lower(), col(User.role).in_(set(roles))
    )
    if state_code is not None:
        statement = statement.where(col(User.state_code) == state_code.upper())
    return (await session.execute(statement)).scalar_one_or_none()


async def create_user(
    session: AsyncSession,
    ctx: ChangeContext,
    *,
    email: str,
    given_name: str | None,
    family_name: str | None,
    role: Role,
    state_code: str | None,
    permissions: dict[str, list[str]],
    public_id: UUID | None = None,
) -> User:
    """Add an active user and return them, with the ID the database gave them.

    ``state_code`` is the state a state staff member works for, and None for everyone else.
    ``public_id`` is the ID of their Cognito account. Without it, the user is linked to their
    account when they first sign in.
    """
    # users.id comes from the database on flush.
    user = User(  # type: ignore[call-arg]
        email=email,
        public_id=public_id,
        given_name=given_name,
        family_name=family_name,
        role=role,
        state_code=state_code,
        is_active=True,
        permissions=permissions,
        created_by=ctx.user_id,
    )
    session.add(user)
    await session.flush()
    return user


async def create_user_with_audit_entry_and_invitation(
    session: AsyncSession,
    ctx: ChangeContext,
    *,
    email: str,
    given_name: str,
    family_name: str,
    role: Role,
    state_code: str | None,
    permissions: dict[str, list[str]],
) -> User:
    """Add an active staff user, write the ``user.created`` audit entry, and emit ``user.invited``.

    The event has the Worker create the user in Cognito, which emails them a temporary
    password. The arguments are ``create_user``'s. Returns the user; the caller commits.
    """
    user = await create_user(
        session,
        ctx,
        email=email,
        given_name=given_name,
        family_name=family_name,
        role=role,
        state_code=state_code,
        permissions=permissions,
    )
    after = {'role': role.value, 'state_code': state_code, 'permissions': user.permissions}
    await write_audit_entry(session, ctx, 'user.created', user, after=after)
    await emit_event(session, ctx, EventType.USER_INVITED, user)
    return user


def replace_user_grants_under_key(
    ctx: ChangeContext, user: User, grants_key: str, grants: list[str]
) -> None:
    """Replace the grants ``user`` holds under ``grants_key``; their grants under other keys stay.

    ``grants_key`` is a state code, or ``permissions.COMMISSION_GRANTS_KEY`` for a Commission staff member.
    ``grants`` are ``Permission`` values.
    """
    # A new dict, not an edit in place: SQLAlchemy sees a JSONB change only when the value is replaced.
    user.permissions = {**user.permissions, grants_key: grants}
    user.updated_by = ctx.user_id


def deactivate_user(ctx: ChangeContext, user: User) -> None:
    """Mark ``user`` inactive, so the API refuses their requests from now on. Their Cognito account stays as it is."""
    user.is_active = False
    user.updated_by = ctx.user_id
