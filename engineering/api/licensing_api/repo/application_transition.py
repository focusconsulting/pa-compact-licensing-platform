"""Change a participation application's status.

This is not in ``participation_application.py`` because it imports ``history``, which imports
that module.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from sqlalchemy.ext.asyncio import AsyncSession

from licensing_api.repo import history
from licensing_api.repo.domain_event import EventType, emit_event
from licensing_api.repo.participation_application import (
    APPLICATION_TRANSITIONS,
    ApplicationStatus,
    ParticipationApplication,
)

if TYPE_CHECKING:
    # Annotations only: licensing_api.context imports the repo package, so a runtime import would be circular.
    from licensing_api.context import ChangeContext

# The events emitted when a PA submits or resubmits their application. For these two changes
# the history row stores every field of the application, not only the fields that changed. A
# draft writes no history, so the first submission has nothing earlier to compare with, and
# the state then sees each resubmission as a whole.
_SUBMISSION_EVENTS = frozenset({EventType.APPLICATION_SUBMITTED, EventType.APPLICATION_RESUBMITTED})


class InvalidTransitionError(ValueError):
    """Raised when a record's list of allowed moves, such as ``APPLICATION_TRANSITIONS``, does not allow the status change."""


def check_application_transition(
    application: ParticipationApplication, new_status: ApplicationStatus
) -> None:
    """Raise ``InvalidTransitionError`` unless ``application`` may move to ``new_status``."""
    current = ApplicationStatus(application.status)
    if new_status not in APPLICATION_TRANSITIONS.get(current, frozenset()):
        raise InvalidTransitionError(f'An application that is {current} cannot become {new_status}')


async def move_application_to_status(
    session: AsyncSession,
    ctx: ChangeContext,
    application: ParticipationApplication,
    new_status: ApplicationStatus,
    event: EventType | None,
    **fields: Any,
) -> None:
    """Write the status change, a history row, and ``event`` (if given) in the caller's transaction, which the caller commits.

    ``fields`` are other columns to set in the same change, such as ``withdrawn_at``.
    """
    check_application_transition(application, new_status)
    if new_status == ApplicationStatus.INFO_REQUESTED:
        # A new request for information clears the PA's reply to the last one. The history
        # table still has that reply.
        fields = {'response_note': None, **fields}
    before = None if event in _SUBMISSION_EVENTS else history.snapshot_entity(application)
    for name, value in {'status': new_status, **fields}.items():
        setattr(application, name, value)
    application.updated_by = ctx.user_id
    await history.write_history(session, ctx, application, before=before)
    if event is not None:
        await emit_event(session, ctx, event, application)
