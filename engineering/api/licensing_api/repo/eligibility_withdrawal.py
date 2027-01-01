"""Withdraw the eligibility of a PA a state found eligible, and find the application it rests on.

Staff read this as rescinding eligibility.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.repo.application_transition import move_application_to_status
from licensing_api.repo.base import utc_now
from licensing_api.repo.cascade import deactivate_privileges, withdraw_open_privilege_requests
from licensing_api.repo.domain_event import EventType
from licensing_api.repo.participation_application import (
    ApplicationStatus,
    ParticipationApplication,
)
from licensing_api.repo.privilege import DeactivationReason, Privilege

if TYPE_CHECKING:
    # Annotations only: licensing_api.context imports the repo package, so a runtime import would be circular.
    from licensing_api.context import ChangeContext


async def find_eligible_application(
    session: AsyncSession, practitioner_id: int, *, for_update: bool = False
) -> ParticipationApplication | None:
    """Return the application that makes this PA eligible for privileges, or None when they are not eligible.

    The database allows at most one. Code that requests or issues a privilege passes
    ``for_update``, which locks the application until the caller's transaction ends, so that
    the state cannot withdraw the PA's eligibility halfway through.
    """
    statement = select(ParticipationApplication).where(
        col(ParticipationApplication.practitioner_id) == practitioner_id,
        col(ParticipationApplication.status) == ApplicationStatus.ELIGIBLE,
    )
    if for_update:
        # Read the row again once it is locked, in case it changed after the session first loaded it.
        statement = statement.with_for_update().execution_options(populate_existing=True)
    return (await session.scalars(statement)).one_or_none()


async def withdraw_eligibility(
    session: AsyncSession, ctx: ChangeContext, application: ParticipationApplication, reason: str
) -> list[Privilege]:
    """Withdraw the PA's eligibility, deactivate every active privilege they hold (Rule 3 §3.9(b)), and withdraw their open privilege requests.

    All of it happens in the caller's transaction, which the caller commits. Returns the privileges
    deactivated. Raises ``InvalidTransitionError`` when the application is not eligible.

    ``reason`` is stored on the application only. It is not copied to the privileges as their
    note, because the PA and the remote states read that note.
    """
    now = utc_now()
    await move_application_to_status(
        session,
        ctx,
        application,
        ApplicationStatus.ELIGIBILITY_WITHDRAWN,
        EventType.APPLICATION_ELIGIBILITY_WITHDRAWN,
        eligibility_withdrawn_at=now,
        eligibility_withdrawal_reason=reason,
    )
    await withdraw_open_privilege_requests(
        session, ctx, practitioner_id=application.practitioner_id, withdrawn_at=now
    )
    return await deactivate_privileges(
        session,
        ctx,
        practitioner_id=application.practitioner_id,
        reason=DeactivationReason.ELIGIBILITY_WITHDRAWN,
        effective_at=now,
    )
