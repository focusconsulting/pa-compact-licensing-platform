"""Change a privilege request's status.

This is not in ``privilege_request.py`` because it imports ``history``, which imports that module.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from sqlalchemy.ext.asyncio import AsyncSession

from licensing_api.repo import history
from licensing_api.repo.application_transition import InvalidTransitionError
from licensing_api.repo.domain_event import EventType, emit_event
from licensing_api.repo.privilege_request import (
    PRIVILEGE_REQUEST_TRANSITIONS,
    PrivilegeRequest,
    PrivilegeRequestStatus,
)

if TYPE_CHECKING:
    # Annotations only: licensing_api.context imports the repo package, so a runtime import would be circular.
    from licensing_api.context import ChangeContext


async def move_privilege_request_to_status(
    session: AsyncSession,
    ctx: ChangeContext,
    request: PrivilegeRequest,
    new_status: PrivilegeRequestStatus,
    event: EventType,
    **fields: Any,
) -> None:
    """Write the status change, a history row, and ``event`` in the caller's transaction, which the caller commits.

    ``fields`` are other columns to set in the same change, such as ``submitted_at``.
    """
    current = PrivilegeRequestStatus(request.status)
    if new_status not in PRIVILEGE_REQUEST_TRANSITIONS.get(current, frozenset()):
        raise InvalidTransitionError(
            f'A privilege request that is {current} cannot become {new_status}'
        )
    before = history.snapshot_entity(request)
    for name, value in {'status': new_status, **fields}.items():
        setattr(request, name, value)
    request.updated_by = ctx.user_id
    await history.write_history(session, ctx, request, before=before)
    await emit_event(session, ctx, event, request)
