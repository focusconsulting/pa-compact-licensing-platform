"""Look up the signed-in PA's own practitioner record. Every ``/me`` route about a PA's record starts here."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.errors import AppError, ErrorCode
from licensing_api.repo.practitioner import Practitioner
from licensing_api.repo.user import User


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
