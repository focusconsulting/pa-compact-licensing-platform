"""Helpers for tests of the emails the system sends: run an email handler as the Worker would and read back the emails it queued, and find the test email template."""

from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import SQLModel, col, select

from licensing_api.context import ChangeContext, get_system_context
from licensing_api.events import Handler
from licensing_api.repo.domain_event import EventType, emit_event
from licensing_api.repo.notification import Notification
from licensing_api.repo.state_contact import EMAIL_LIST_PURPOSES
from licensing_api.repo.user import User
from tests.event_helpers import emit_event_and_run_handler
from tests.factories import make_state_contact

# The directory of the ``example`` email template, which only tests send.
TEST_TEMPLATES_DIR = Path(__file__).parent / 'email_templates'
# The Commission operations mailbox that tests set ``commission_ops_email`` to.
OPS_TEST_EMAIL = 'commission-ops@demo.example'


async def generate_test_contacts(session: AsyncSession, *states: str) -> None:
    """Insert one contact for each notification purpose in each of ``states``, with the address ``<state>-<purpose>@demo.example``."""
    for state in states:
        for purpose in EMAIL_LIST_PURPOSES:
            await make_state_contact(
                session, state, purpose, f'{state.lower()}-{purpose}@demo.example'
            )


async def run_handler(
    session: AsyncSession,
    handler: Handler,
    event_type: EventType,
    record: SQLModel,
    *,
    caused_by: User | None = None,
) -> list[tuple[str, str, dict]]:
    """Emit an ``event_type`` event about ``record``, run ``handler`` for it, and return every notification queued so far.

    Each notification is returned as a ``(template, recipient address, context)`` tuple, in
    the order they were queued. ``caused_by`` is the user whose change emitted the event, by
    default the system user.
    """
    if caused_by is None:
        await emit_event_and_run_handler(session, handler, event_type, record)
    else:
        ctx = await get_system_context(session)
        emitter = ChangeContext(caused_by.id, ctx.request_id)
        event = await emit_event(session, emitter, event_type, record)
        await handler.run(session, ctx, event)
    statement = select(Notification).order_by(col(Notification.id))
    return [
        (notification.template, notification.recipient_email, notification.context)
        for notification in (await session.scalars(statement)).all()
    ]
