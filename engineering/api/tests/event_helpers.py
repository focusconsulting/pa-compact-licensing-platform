"""Helpers for tests of the events the system records and of the Worker's handlers of them."""

from sqlalchemy import and_, or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import SQLModel, col, select

from licensing_api.context import get_system_context
from licensing_api.events import Handler
from licensing_api.repo.base import get_entity_ref
from licensing_api.repo.domain_event import DomainEvent, EventType, emit_event


async def emit_event_and_run_handler(
    session: AsyncSession, handler: Handler, event_type: EventType, record: SQLModel
) -> DomainEvent:
    """Emit an ``event_type`` event about ``record`` as the system user, run ``handler`` for it as the Worker would, and return the event."""
    ctx = await get_system_context(session)
    event = await emit_event(session, ctx, event_type, record)
    await handler.run(session, ctx, event)
    return event


async def fetch_event_types_about_records(session: AsyncSession, *records: SQLModel) -> list[str]:
    """Return the type of every event recorded about any of ``records``, oldest first.

    Each record is a row that has been written to the database. An event is about the row
    that was passed to ``emit_event`` when it was emitted.
    """
    record_refs = [get_entity_ref(record) for record in records]
    statement = (
        select(DomainEvent.type)
        .where(
            or_(
                *(
                    and_(
                        col(DomainEvent.aggregate_type) == ref.type,
                        col(DomainEvent.aggregate_id).is_not_distinct_from(ref.id),
                        col(DomainEvent.aggregate_key).is_not_distinct_from(ref.key),
                    )
                    for ref in record_refs
                )
            )
        )
        .order_by(col(DomainEvent.id))
    )
    return list((await session.scalars(statement)).all())
