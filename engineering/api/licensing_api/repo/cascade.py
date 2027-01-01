"""End a PA's privileges, and their requests for more.

All code that deactivates privileges calls ``deactivate_privileges``. These functions are not in
``privilege.py`` and ``privilege_request.py`` because they import ``history``, which imports both.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.repo import history
from licensing_api.repo.domain_event import EventType, emit_event
from licensing_api.repo.privilege import AdministratorStatus, DeactivationReason, Privilege
from licensing_api.repo.privilege_request import (
    OPEN_REQUEST_STATUSES,
    PrivilegeRequest,
    PrivilegeRequestStatus,
)
from licensing_api.repo.privilege_request_transition import move_privilege_request_to_status

if TYPE_CHECKING:
    # Annotations only: licensing_api.context imports the repo package, so a runtime import would be circular.
    from licensing_api.context import ChangeContext


async def deactivate_privileges(
    session: AsyncSession,
    ctx: ChangeContext,
    *,
    practitioner_id: int,
    reason: DeactivationReason,
    effective_at: datetime,
    note: str | None = None,
    remote_state_code: str | None = None,
) -> list[Privilege]:
    """Deactivate every active privilege of the practitioner, or only those in one remote state.

    Runs in the caller's transaction, beside the change that triggers it: sets
    ``administrator_status``, the reason, ``deactivated_at`` (``effective_at``), and
    the note, with one history row and one ``privilege.deactivated`` event per
    privilege. The PA's notification comes from that event's handler. Nothing
    reactivates a privilege (ML §4.C), so an inactive one is left as it is.
    """
    statement = (
        select(Privilege)
        .where(
            col(Privilege.practitioner_id) == practitioner_id,
            col(Privilege.administrator_status) == AdministratorStatus.ACTIVE,
        )
        .order_by(col(Privilege.id))
        .with_for_update()
    )
    if remote_state_code is not None:
        statement = statement.where(col(Privilege.remote_state_code) == remote_state_code)
    privileges = list((await session.scalars(statement)).all())
    for privilege in privileges:
        before = history.snapshot_entity(privilege)
        privilege.administrator_status = AdministratorStatus.INACTIVE
        privilege.deactivation_reason = reason
        privilege.deactivated_at = effective_at
        privilege.deactivation_note = note
        privilege.updated_by = ctx.user_id
        await history.write_history(
            session, ctx, privilege, before=before, effective_at=effective_at
        )
        await emit_event(
            session,
            ctx,
            EventType.PRIVILEGE_DEACTIVATED,
            privilege,
            {
                'privilege_id': privilege.id,
                'practitioner_id': practitioner_id,
                'remote_state_code': privilege.remote_state_code,
                'reason': reason,
            },
        )
    return privileges


async def withdraw_open_privilege_requests(
    session: AsyncSession, ctx: ChangeContext, *, practitioner_id: int, withdrawn_at: datetime
) -> list[PrivilegeRequest]:
    """Withdraw each of the PA's privilege requests that awaits payment or a remote state's decision.

    Runs in the caller's transaction, and writes one history row and one ``privilege.withdrawn``
    event for each request. Returns the requests withdrawn. Fees already paid are not refunded.

    The caller first ends any checkout still open for these requests, with
    ``expire_open_checkouts_for_practitioner``, so the PA cannot pay for a request withdrawn here.
    """
    requests = list(
        (
            await session.scalars(
                select(PrivilegeRequest)
                .where(
                    col(PrivilegeRequest.practitioner_id) == practitioner_id,
                    col(PrivilegeRequest.status).in_(OPEN_REQUEST_STATUSES),
                )
                # Recording a payment locks requests in this order too, so that neither waits
                # for a request the other holds.
                .order_by(col(PrivilegeRequest.id))
                .with_for_update()
                # Use each row as it is once locked, in case it changed after the session loaded it.
                .execution_options(populate_existing=True)
            )
        ).all()
    )
    for request in requests:
        await move_privilege_request_to_status(
            session,
            ctx,
            request,
            PrivilegeRequestStatus.WITHDRAWN,
            EventType.PRIVILEGE_WITHDRAWN,
            withdrawn_at=withdrawn_at,
        )
    return requests
