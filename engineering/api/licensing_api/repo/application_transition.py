"""Moving a participation application between statuses.

Its own module because ``history`` imports the application model.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from sqlalchemy.ext.asyncio import AsyncSession

from licensing_api.repo import history
from licensing_api.repo.domain_event import EventType, emit
from licensing_api.repo.participation_application import (
    APPLICATION_TRANSITIONS,
    ApplicationStatus,
    ParticipationApplication,
)

if TYPE_CHECKING:
    # Annotations only: licensing_api.context imports the repo package, so a runtime import would be circular.
    from licensing_api.context import ChangeContext

# The events for a PA sending their application. An application's history starts when its
# state of qualifying license receives it, so these moves record the whole application, not
# only what changed since the last history row.
_SENT = frozenset({EventType.APPLICATION_SUBMITTED, EventType.APPLICATION_RESUBMITTED})


class InvalidTransitionError(ValueError):
    """``APPLICATION_TRANSITIONS`` does not allow the move."""


async def move(
    session: AsyncSession,
    ctx: ChangeContext,
    application: ParticipationApplication,
    to: ApplicationStatus,
    event: EventType | None,
    **fields: Any,
) -> None:
    """Set the status and ``fields``, then write history and ``event`` in the caller's transaction. The caller commits."""
    current = ApplicationStatus(application.status)
    if to not in APPLICATION_TRANSITIONS.get(current, frozenset()):
        raise InvalidTransitionError(f'An application that is {current} cannot become {to}')
    if to == ApplicationStatus.INFO_REQUESTED:
        # A new request starts without a reply; history keeps the last one.
        fields = {'response_note': None, **fields}
    before = None if event in _SENT else history.snapshot(application)
    for name, value in {'status': to, **fields}.items():
        setattr(application, name, value)
    application.updated_by = ctx.user_id
    await history.write_history(session, ctx, application, before=before)
    if event is not None:
        await emit(session, ctx, event, application)
