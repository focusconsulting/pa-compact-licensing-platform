"""Create a PA's records when they first sign in, and look up the signed-in PA's own practitioner record.

Every ``/me`` route about a PA's record starts here.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.auth import AuthClaims
from licensing_api.errors import AppError, ErrorCode
from licensing_api.repo import user as users
from licensing_api.repo.domain_event import EventType, emit_event
from licensing_api.repo.history import write_history
from licensing_api.repo.practitioner import Practitioner
from licensing_api.repo.user import Role, User

if TYPE_CHECKING:
    # Annotations only: licensing_api.context imports this module, so a runtime import would be circular.
    from licensing_api.context import ChangeContext

logger = logging.getLogger(__name__)


async def register_practitioner(
    session: AsyncSession, ctx: ChangeContext, claims: AuthClaims
) -> User:
    """Create the user and practitioner records of a PA signing in for the first time, and commit.

    The PA's account in the PA user pool is the only record of them until now. The
    ``practitioner.registered`` event this emits sends their welcome email. The practitioner
    record starts empty: the sign-in email stays on the user, and the PA fills in the rest.

    Raises ``403 USER_NOT_FOUND`` when a user in another role already has the email.
    """
    try:
        async with session.begin_nested():
            user = await users.create_user(
                session,
                ctx,
                email=claims.email.lower(),
                given_name=None,
                family_name=None,
                role=Role.LICENSEE,
                state_code=None,
                permissions={},
                public_id=claims.sub,
            )
    except IntegrityError as error:
        # The email or the account ID is already on a user. When it is this account's, another
        # request from the same PA created it a moment ago.
        user = await users.get_user_by_public_id(session, claims.sub)
        if user is None:
            raise AppError(403, ErrorCode.UserNotFound, ['User not found']) from error
        return user

    # practitioners.id comes from the database on flush.
    practitioner = Practitioner(user_id=user.id, created_by=ctx.user_id)  # type: ignore[call-arg]
    session.add(practitioner)
    await write_history(session, ctx, practitioner, before=None)
    await emit_event(session, ctx, EventType.PRACTITIONER_REGISTERED, practitioner)
    await session.commit()
    logger.info(
        'practitioner registered',
        extra={'practitioner_id': practitioner.id, 'outcome': 'registered'},
    )
    return user


async def get_own_practitioner(
    session: AsyncSession, caller: User, *, for_update: bool = False
) -> Practitioner:
    """Return the caller's practitioner record. Raises ``404 NOT_FOUND`` when they have none.

    ``for_update`` locks the row until the transaction ends, for a caller that is about to change it.
    """
    statement = select(Practitioner).where(col(Practitioner.user_id) == caller.id)
    if for_update:
        statement = statement.with_for_update()
    practitioner = (await session.scalars(statement)).one_or_none()
    if practitioner is None:
        raise AppError(404, ErrorCode.NotFound, ['You have no practitioner record'])
    return practitioner


async def get_own_practitioner_id(session: AsyncSession, caller: User) -> int:
    """Return the ID of the caller's practitioner record. Raises ``404 NOT_FOUND`` when they have none."""
    practitioner_id = (
        await session.scalars(
            select(col(Practitioner.id)).where(col(Practitioner.user_id) == caller.id)
        )
    ).one_or_none()
    if practitioner_id is None:
        raise AppError(404, ErrorCode.NotFound, ['You have no practitioner record'])
    return practitioner_id
