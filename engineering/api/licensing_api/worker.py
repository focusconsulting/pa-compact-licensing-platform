"""The Worker: a background process that runs the handlers for stored events, sends queued email, and records malware scan results.

``python -m licensing_api.worker`` runs it until SIGTERM or SIGINT; ``just worker`` runs it locally.
"""

from __future__ import annotations

import asyncio
import logging
import signal
from collections.abc import Awaitable, Callable
from contextlib import suppress
from datetime import datetime, timedelta

from sqlalchemy import func, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlmodel import col, select

from licensing_api.config import Settings, UserPool, settings
from licensing_api.context import get_system_context
from licensing_api.events import HandlerRegistry
from licensing_api.fsmb import create_fsmb_client
from licensing_api.handlers import build_worker_handlers
from licensing_api.identity import create_identity_provider
from licensing_api.logging_config import configure_logging
from licensing_api.nccpa import create_nccpa_client
from licensing_api.notifications.sender import send_pending_notifications
from licensing_api.repo.base import utc_now
from licensing_api.repo.domain_event import DomainEvent, DomainEventDelivery, EventType
from licensing_api.scans import check_document_scans
from licensing_api.storage import Storage, create_storage

logger = logging.getLogger(__name__)

# A delivery (one handler's run for one event) that fails this many times is never tried again,
# which the code calls dead-lettered, and raises an alarm.
MAX_ATTEMPTS = 5
# The delay doubles after each failure: 30 s, 1 min, 2 min, 4 min.
FIRST_RETRY_DELAY = timedelta(seconds=30)
# Postgres cancels a handler's query that runs longer, which fails the delivery like any error.
# asyncio.timeout is not used: cancelling mid-query breaks the connection, so the failure could
# not be recorded.
HANDLER_STATEMENT_TIMEOUT = timedelta(seconds=60)
# An idle Worker waits this long before looking for new events again.
IDLE_POLL_INTERVAL = timedelta(seconds=1)
# How often the Worker logs how long the oldest waiting event has waited. The alarm on that
# number looks at five minutes at a time, so a line a minute gives it several to read.
WAITING_EVENT_AGE_LOG_INTERVAL = timedelta(minutes=1)
_MAX_ERROR_LENGTH = 2000
_KNOWN_EVENT_TYPES = frozenset(EventType)
_STOP_SIGNALS = (signal.SIGTERM, signal.SIGINT)


async def main() -> None:
    """Run the Worker with every handler until SIGTERM (an ECS stop) or SIGINT."""
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for stop_signal in _STOP_SIGNALS:
        loop.add_signal_handler(stop_signal, stop.set)
    engine = create_async_engine(
        settings.db_url, pool_pre_ping=True, connect_args=settings.db_connect_args
    )
    # One NCCPA client and one FSMB client for the whole process, so every lookup shares their connections and tokens.
    nccpa = create_nccpa_client(settings)
    fsmb = create_fsmb_client(settings)
    try:
        await run_worker(
            async_sessionmaker(engine, expire_on_commit=False),
            HandlerRegistry(
                build_worker_handlers(
                    create_identity_provider(settings, UserPool.STAFF),
                    create_identity_provider(settings, UserPool.PA),
                    nccpa,
                    fsmb,
                )
            ),
            settings,
            create_storage(settings),
            stop,
        )
    finally:
        await nccpa.aclose()
        await fsmb.aclose()
        await engine.dispose()
        for stop_signal in _STOP_SIGNALS:
            loop.remove_signal_handler(stop_signal)


async def run_worker(
    session_factory: async_sessionmaker[AsyncSession],
    registry: HandlerRegistry,
    settings: Settings,
    storage: Storage,
    stop: asyncio.Event,
    *,
    idle_poll_interval: timedelta = IDLE_POLL_INTERVAL,
) -> None:
    """Deliver events, send email, and record scans until ``stop`` is set.

    Scans run in their own loop, so a user waiting on a scan never waits behind a batch of
    deliveries, and a slow S3 never holds up events or email. Each of those two loops waits
    ``idle_poll_interval`` whenever it finds nothing due, and checks ``stop`` between batches,
    so a delivery in progress always finishes and commits; ECS waits 30 seconds after SIGTERM
    before it kills the task. A third loop logs the age of the oldest waiting event once every
    ``WAITING_EVENT_AGE_LOG_INTERVAL``. It is separate so that the age is still logged, and
    its alarm can still fire, while a delivery hangs.
    """

    async def deliver_events_and_send_email() -> int:
        attempted = await dispatch_events(session_factory, registry)
        # Email is sent after dispatch, so that email a handler has just queued goes out in the
        # same pass.
        return attempted + await send_pending_notifications(session_factory, settings)

    async def record_document_scans() -> int:
        return await check_document_scans(session_factory, storage)

    async def log_oldest_waiting_event_age_then_wait() -> int:
        await log_oldest_waiting_event_age(session_factory)
        # Returning 0 makes the loop wait the whole interval before it logs again.
        return 0

    logger.info('Worker started')
    async with asyncio.TaskGroup() as loops:
        loops.create_task(
            _repeat_until_stopped(deliver_events_and_send_email, stop, idle_poll_interval)
        )
        loops.create_task(_repeat_until_stopped(record_document_scans, stop, idle_poll_interval))
        loops.create_task(
            _repeat_until_stopped(
                log_oldest_waiting_event_age_then_wait, stop, WAITING_EVENT_AGE_LOG_INTERVAL
            )
        )
    logger.info('Worker stopped')


async def _repeat_until_stopped(
    step: Callable[[], Awaitable[int]], stop: asyncio.Event, idle_poll_interval: timedelta
) -> None:
    """Call ``step`` again and again until ``stop`` is set, waiting ``idle_poll_interval`` after each call that returns 0."""
    while not stop.is_set():
        if await step() == 0:
            with suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), idle_poll_interval.total_seconds())


async def log_oldest_waiting_event_age(session_factory: async_sessionmaker[AsyncSession]) -> None:
    """Log how many seconds the oldest waiting event has waited, or 0 when no event waits.

    An alarm reads the number from this log line and fires when events wait too long
    (``alerting.tf`` in the infrastructure code). The line says nothing else about the event.
    """
    oldest = await get_oldest_waiting_event_time(session_factory)
    age = utc_now() - oldest if oldest else timedelta(0)
    logger.info(
        'Oldest waiting event age',
        extra={'oldest_waiting_event_age_seconds': int(age.total_seconds())},
    )


async def get_oldest_waiting_event_time(
    session_factory: async_sessionmaker[AsyncSession],
) -> datetime | None:
    """Return when the oldest event that is still waiting was recorded, or None when no event waits.

    An event waits until the Worker has created its deliveries and every one of them has
    succeeded, so an event whose delivery failed and will be tried again still waits. A
    delivery that failed for the last time no longer counts: it has raised its own alarm.
    """
    not_yet_given_deliveries = select(func.min(col(DomainEvent.occurred_at))).where(
        col(DomainEvent.dispatched_at).is_(None)
    )
    with_a_delivery_still_to_run = (
        select(func.min(col(DomainEvent.occurred_at)))
        .join(DomainEventDelivery, col(DomainEventDelivery.event_id) == col(DomainEvent.event_id))
        .where(
            col(DomainEventDelivery.handled_at).is_(None),
            col(DomainEventDelivery.dead_lettered_at).is_(None),
        )
    )
    # Each half reads only waiting rows, through the index the Worker finds its work with, so
    # the query stays cheap however many events are stored. LEAST ignores a half that is empty.
    oldest_of_both = select(
        func.least(
            not_yet_given_deliveries.scalar_subquery(),
            with_a_delivery_still_to_run.scalar_subquery(),
        )
    )
    async with session_factory() as session:
        return await session.scalar(oldest_of_both)


async def dispatch_events(
    session_factory: async_sessionmaker[AsyncSession],
    registry: HandlerRegistry,
    *,
    batch_size: int = 100,
) -> int:
    """Create a delivery for each handler of each new event, then run up to ``batch_size`` due ones.

    Each delivery runs in its own transaction and locks its row, and a Worker skips rows
    another Worker has locked, so two Workers never run the same one; the handler's writes and
    ``handled_at`` commit together, and a handler that raises has its writes rolled back. Returns
    the number of deliveries attempted, successful or not. Tests call this to run every
    delivery that is waiting.
    """
    await _create_deliveries_for_new_events(session_factory, registry, batch_size)
    attempted = 0
    while attempted < batch_size and await _run_next_due_delivery(session_factory, registry):
        attempted += 1
    return attempted


async def _create_deliveries_for_new_events(
    session_factory: async_sessionmaker[AsyncSession], registry: HandlerRegistry, batch_size: int
) -> None:
    async with session_factory() as session, session.begin():
        undispatched = (
            select(DomainEvent)
            .where(col(DomainEvent.dispatched_at).is_(None))
            .order_by(col(DomainEvent.id))
            .limit(batch_size)
            .with_for_update(skip_locked=True)
        )
        events = (await session.scalars(undispatched)).all()
        if not events:
            return
        deliveries = [
            {'event_id': event.event_id, 'handler': declared.name}
            for event in events
            for declared in registry.get_handlers_for_event(event.type)
        ]
        for event in events:
            if event.type not in _KNOWN_EVENT_TYPES:
                # The event is still marked dispatched, so one bad row cannot hold up the events
                # after it.
                logger.error(
                    'Event type is not an EventType; no handler will run',
                    extra={
                        'event_id': str(event.event_id),
                        'event_type': event.type,
                        'outcome': 'dead_lettered',
                    },
                )
        if deliveries:
            await session.execute(
                insert(DomainEventDelivery).values(deliveries).on_conflict_do_nothing()
            )
        await session.execute(
            update(DomainEvent)
            .where(col(DomainEvent.id).in_([event.id for event in events]))
            .values(dispatched_at=func.now())
        )


async def _run_next_due_delivery(
    session_factory: async_sessionmaker[AsyncSession], registry: HandlerRegistry
) -> bool:
    """Run the handler for the next delivery that is due, and record whether it succeeded.

    Returns True when a delivery was attempted, and False when none is due.
    """
    async with session_factory() as session, session.begin():
        due = (
            select(DomainEventDelivery)
            .where(
                col(DomainEventDelivery.handled_at).is_(None),
                col(DomainEventDelivery.dead_lettered_at).is_(None),
                col(DomainEventDelivery.next_attempt_at) <= func.now(),
            )
            .order_by(col(DomainEventDelivery.next_attempt_at))
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        delivery = (await session.scalars(due)).one_or_none()
        if delivery is None:
            return False
        event_query = select(DomainEvent).where(col(DomainEvent.event_id) == delivery.event_id)
        event = (await session.scalars(event_query)).one()
        log = {
            'event_id': str(event.event_id),
            'event_type': event.type,
            'handler': delivery.handler,
        }

        declared = registry.get_handler_by_name(delivery.handler)
        attempts = delivery.attempts + 1
        if declared is None:
            await _update_delivery(
                session,
                delivery,
                attempts=attempts,
                last_error=f'No handler is registered as {delivery.handler!r}',
                dead_lettered_at=func.now(),
            )
            logger.error('Event dead-lettered', extra={**log, 'outcome': 'dead_lettered'})
            return True

        ctx = await get_system_context(session, event.request_id)
        timeout_ms = str(int(HANDLER_STATEMENT_TIMEOUT.total_seconds() * 1000))
        await session.execute(select(func.set_config('statement_timeout', timeout_ms, True)))
        try:
            async with session.begin_nested():
                await declared.run(session, ctx, event)
        # A handler may raise anything; the failure is recorded on the delivery and retried.
        except Exception as error:
            failure = {
                'attempts': attempts,
                'last_error': f'{type(error).__name__}: {error}'[:_MAX_ERROR_LENGTH],
            }
            if attempts >= MAX_ATTEMPTS:
                await _update_delivery(session, delivery, **failure, dead_lettered_at=func.now())
                logger.exception(
                    'Event dead-lettered',
                    extra={**log, 'attempts': attempts, 'outcome': 'dead_lettered'},
                )
            else:
                delay = FIRST_RETRY_DELAY * 2 ** (attempts - 1)
                await _update_delivery(
                    session, delivery, **failure, next_attempt_at=func.now() + delay
                )
                logger.warning(
                    'Event handler failed',
                    exc_info=True,
                    extra={**log, 'attempts': attempts, 'outcome': 'failed'},
                )
            return True

        await _update_delivery(session, delivery, attempts=attempts, handled_at=func.now())
        logger.info('Event handled', extra={**log, 'outcome': 'handled'})
        return True


async def _update_delivery(
    session: AsyncSession, delivery: DomainEventDelivery, **values: object
) -> None:
    await session.execute(
        update(DomainEventDelivery)
        .where(
            col(DomainEventDelivery.event_id) == delivery.event_id,
            col(DomainEventDelivery.handler) == delivery.handler,
        )
        .values(**values)
    )


if __name__ == '__main__':
    # Run from the imported module, so log records name it rather than '__main__'.
    import licensing_api.worker as entry_point

    configure_logging()
    asyncio.run(entry_point.main())
