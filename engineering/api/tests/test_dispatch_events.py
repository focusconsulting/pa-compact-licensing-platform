"""The dispatcher: each event reaches each of its handlers once, a failed handler is retried, and after repeated failures the Worker gives up on it, which the code calls dead-lettering (ADR-0012)."""

import asyncio
import logging
import time
from collections import Counter
from datetime import timedelta
from uuid import UUID

from sqlalchemy import insert, text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlmodel import col, select

from licensing_api import worker
from licensing_api.context import ChangeContext, get_system_context
from licensing_api.events import HandlerRegistry, handler
from licensing_api.repo.domain_event import DomainEvent, DomainEventDelivery, EventType, emit_event
from licensing_api.repo.notification import Notification, queue_notification
from licensing_api.repo.state import State
from licensing_api.worker import MAX_ATTEMPTS, dispatch_events


async def _emit_event_about_kansas(
    sessions: async_sessionmaker[AsyncSession], event_type: EventType, request_id: str = 'req-1'
) -> UUID:
    """Emit an ``event_type`` event about the state of Kansas as the system user, commit it, and return its event ID."""
    async with sessions() as session, session.begin():
        ctx = await get_system_context(session, request_id)
        state = await session.get(State, 'KS')
        assert state is not None
        return (await emit_event(session, ctx, event_type, state)).event_id


async def _fetch_deliveries(
    sessions: async_sessionmaker[AsyncSession],
) -> list[DomainEventDelivery]:
    """Return every delivery in the database, ordered by handler name."""
    async with sessions() as session:
        statement = select(DomainEventDelivery).order_by(col(DomainEventDelivery.handler))
        return list((await session.scalars(statement)).all())


async def _fetch_notifications(sessions: async_sessionmaker[AsyncSession]) -> list[Notification]:
    """Return every queued email in the database."""
    async with sessions() as session:
        return list((await session.scalars(select(Notification))).all())


async def _make_every_delivery_due(sessions: async_sessionmaker[AsyncSession]) -> None:
    """Set every delivery's next attempt to now, so that a retry need not wait out its delay."""
    async with sessions() as session, session.begin():
        await session.execute(update(DomainEventDelivery).values(next_attempt_at=text('now()')))


class RecordingHandler:
    """A handler that records the event and context of each call, and raises on its first ``failures`` calls."""

    def __init__(self, failures: int = 0) -> None:
        self.handled_event_ids: list[UUID] = []
        self.contexts: list[ChangeContext] = []
        self.failures_remaining = failures

    async def __call__(self, session: AsyncSession, ctx: ChangeContext, event: DomainEvent) -> None:
        self.handled_event_ids.append(event.event_id)
        self.contexts.append(ctx)
        if self.failures_remaining:
            self.failures_remaining -= 1
            raise RuntimeError('mail server unreachable')


async def _queue_welcome_email(
    session: AsyncSession, ctx: ChangeContext, event: DomainEvent
) -> None:
    """Queue an email in the handler's transaction, so a test can check that the write was rolled back."""
    await queue_notification(
        session,
        ctx,
        template='welcome',
        recipient_email='pa@example.com',
        context={},
        idempotency_key=f'{event.event_id}:tests.queue_welcome_email',
    )


async def test_an_event_runs_each_handler_registered_for_its_type_once(committed_sessions):
    for_issued, for_issued_or_denied, for_another_type = (
        RecordingHandler(),
        RecordingHandler(),
        RecordingHandler(),
    )
    registry = HandlerRegistry(
        [
            handler('tests.for_issued', EventType.PRIVILEGE_ISSUED)(for_issued),
            handler(
                'tests.for_issued_or_denied', EventType.PRIVILEGE_ISSUED, EventType.PRIVILEGE_DENIED
            )(for_issued_or_denied),
            handler('tests.for_another_type', EventType.SII_CLOSED)(for_another_type),
        ]
    )
    event_id = await _emit_event_about_kansas(committed_sessions, EventType.PRIVILEGE_ISSUED)

    handler_runs_attempted = await dispatch_events(committed_sessions, registry)

    # One run for each of the two handlers registered for the event's type.
    assert handler_runs_attempted == 2
    assert for_issued.handled_event_ids == [event_id]
    assert for_issued_or_denied.handled_event_ids == [event_id]
    assert for_another_type.handled_event_ids == []
    deliveries = await _fetch_deliveries(committed_sessions)
    assert [(d.handler, d.attempts, d.handled_at is not None) for d in deliveries] == [
        ('tests.for_issued', 1, True),
        ('tests.for_issued_or_denied', 1, True),
    ]


async def test_dispatching_again_does_not_rerun_a_handler_that_succeeded(committed_sessions):
    for_issued = RecordingHandler()
    registry = HandlerRegistry(
        [handler('tests.for_issued', EventType.PRIVILEGE_ISSUED)(for_issued)]
    )
    event_id = await _emit_event_about_kansas(committed_sessions, EventType.PRIVILEGE_ISSUED)

    assert await dispatch_events(committed_sessions, registry) == 1
    assert await dispatch_events(committed_sessions, registry) == 0

    assert for_issued.handled_event_ids == [event_id]


async def test_a_handler_is_called_as_the_system_user_with_the_events_request_id(
    committed_sessions,
):
    """What a handler writes is recorded as done by the system user, and carries the ID of the request that emitted the event, so the two can be matched in logs and history."""
    for_issued = RecordingHandler()
    registry = HandlerRegistry(
        [handler('tests.for_issued', EventType.PRIVILEGE_ISSUED)(for_issued)]
    )
    await _emit_event_about_kansas(
        committed_sessions, EventType.PRIVILEGE_ISSUED, request_id='req-42'
    )

    await dispatch_events(committed_sessions, registry)

    async with committed_sessions() as session:
        system_user_context = await get_system_context(session, 'req-42')
    assert for_issued.contexts == [system_user_context]


async def test_an_event_with_no_handler_creates_no_delivery_and_is_marked_dispatched(
    committed_sessions,
):
    await _emit_event_about_kansas(committed_sessions, EventType.SII_CLOSED)

    assert await dispatch_events(committed_sessions, HandlerRegistry([])) == 0

    assert await _fetch_deliveries(committed_sessions) == []
    async with committed_sessions() as session:
        event = (await session.scalars(select(DomainEvent))).one()
    assert event.dispatched_at is not None


async def test_an_event_of_an_unknown_type_is_logged_and_the_events_after_it_are_still_handled(
    committed_sessions, caplog
):
    """A stored event can have a type this version of the code does not know, for example after a type is renamed.

    No handler can run for it, so the dispatcher logs an error and marks it dispatched. If it
    stopped there instead, every later event would wait behind it.
    """
    for_issued = RecordingHandler()
    registry = HandlerRegistry(
        [handler('tests.for_issued', EventType.PRIVILEGE_ISSUED)(for_issued)]
    )
    async with committed_sessions() as session, session.begin():
        system_user_context = await get_system_context(session)
        # Inserted directly, because emit_event accepts only a type the code knows.
        await session.execute(
            insert(DomainEvent).values(
                type='privilege.renamed_away',
                aggregate_type='states',
                aggregate_key='KS',
                actor_user_id=system_user_context.user_id,
            )
        )
    later_event_id = await _emit_event_about_kansas(committed_sessions, EventType.PRIVILEGE_ISSUED)

    with caplog.at_level(logging.ERROR, logger='licensing_api.worker'):
        assert await dispatch_events(committed_sessions, registry) == 1

    assert for_issued.handled_event_ids == [later_event_id]
    async with committed_sessions() as session:
        events = (await session.scalars(select(DomainEvent))).all()
    assert [event.dispatched_at is not None for event in events] == [True, True]
    [record] = caplog.records
    assert (record.__dict__['event_type'], record.__dict__['outcome']) == (
        'privilege.renamed_away',
        'dead_lettered',
    )


async def test_a_failing_handler_is_retried_after_a_delay(committed_sessions, caplog):
    fails_once = RecordingHandler(failures=1)
    registry = HandlerRegistry(
        [handler('tests.fails_once', EventType.PRIVILEGE_ISSUED)(fails_once)]
    )
    await _emit_event_about_kansas(committed_sessions, EventType.PRIVILEGE_ISSUED)

    with caplog.at_level(logging.WARNING, logger='licensing_api.worker'):
        assert await dispatch_events(committed_sessions, registry) == 1
    [delivery] = await _fetch_deliveries(committed_sessions)
    assert (delivery.attempts, delivery.last_error, delivery.handled_at) == (
        1,
        'RuntimeError: mail server unreachable',
        None,
    )
    assert delivery.next_attempt_at > delivery.created_at
    assert [r.__dict__['outcome'] for r in caplog.records] == ['failed']

    assert await dispatch_events(committed_sessions, registry) == 0, 'not tried before its delay'

    await _make_every_delivery_due(committed_sessions)
    assert await dispatch_events(committed_sessions, registry) == 1
    [delivery] = await _fetch_deliveries(committed_sessions)
    assert (delivery.attempts, delivery.handled_at is not None) == (2, True)
    assert len(fails_once.handled_event_ids) == 2


async def test_a_handler_that_fails_max_attempts_times_is_dead_lettered_and_not_tried_again(
    committed_sessions, caplog
):
    """A dead-lettered delivery is one the Worker has given up on. It keeps its last error for a person to look into."""
    always_fails = RecordingHandler(failures=MAX_ATTEMPTS)
    registry = HandlerRegistry(
        [handler('tests.always_fails', EventType.PRIVILEGE_ISSUED)(always_fails)]
    )
    await _emit_event_about_kansas(committed_sessions, EventType.PRIVILEGE_ISSUED)

    with caplog.at_level(logging.WARNING, logger='licensing_api.worker'):
        for _ in range(MAX_ATTEMPTS):
            assert await dispatch_events(committed_sessions, registry) == 1
            await _make_every_delivery_due(committed_sessions)
        assert await dispatch_events(committed_sessions, registry) == 0

    [delivery] = await _fetch_deliveries(committed_sessions)
    assert (delivery.attempts, delivery.handled_at) == (MAX_ATTEMPTS, None)
    assert delivery.dead_lettered_at is not None
    outcomes = [r.__dict__['outcome'] for r in caplog.records]
    assert outcomes == ['failed'] * (MAX_ATTEMPTS - 1) + ['dead_lettered']


async def test_a_failing_handlers_database_writes_are_rolled_back(committed_sessions):
    async def queue_email_then_fail(
        session: AsyncSession, ctx: ChangeContext, event: DomainEvent
    ) -> None:
        await _queue_welcome_email(session, ctx, event)
        raise RuntimeError('template missing')

    registry = HandlerRegistry(
        [handler('tests.queue_email_then_fail', EventType.PRIVILEGE_ISSUED)(queue_email_then_fail)]
    )
    await _emit_event_about_kansas(committed_sessions, EventType.PRIVILEGE_ISSUED)

    await dispatch_events(committed_sessions, registry)

    assert await _fetch_notifications(committed_sessions) == []
    [delivery] = await _fetch_deliveries(committed_sessions)
    assert (delivery.attempts, delivery.last_error) == (1, 'RuntimeError: template missing')


async def test_a_handler_that_runs_past_the_statement_timeout_fails_and_its_writes_roll_back(
    committed_sessions, monkeypatch
):
    async def queue_email_then_hang(
        session: AsyncSession, ctx: ChangeContext, event: DomainEvent
    ) -> None:
        await _queue_welcome_email(session, ctx, event)
        await session.execute(text('SELECT pg_sleep(5)'))

    monkeypatch.setattr(worker, 'HANDLER_STATEMENT_TIMEOUT', timedelta(milliseconds=200))
    registry = HandlerRegistry(
        [handler('tests.queue_email_then_hang', EventType.PRIVILEGE_ISSUED)(queue_email_then_hang)]
    )
    await _emit_event_about_kansas(committed_sessions, EventType.PRIVILEGE_ISSUED)

    started = time.monotonic()
    assert await dispatch_events(committed_sessions, registry) == 1
    # The handler's query sleeps for 5 seconds, and the timeout is set to 200 ms above. Under 2
    # seconds shows the query was cut short, with room for a slow machine.
    assert time.monotonic() - started < 2

    [delivery] = await _fetch_deliveries(committed_sessions)
    assert (delivery.attempts, delivery.handled_at) == (1, None)
    assert 'canceling statement due to statement timeout' in (delivery.last_error or '')
    assert await _fetch_notifications(committed_sessions) == []


async def test_a_delivery_whose_handler_is_no_longer_registered_is_dead_lettered_without_a_retry(
    committed_sessions,
):
    event_id = await _emit_event_about_kansas(committed_sessions, EventType.PRIVILEGE_ISSUED)
    await dispatch_events(committed_sessions, HandlerRegistry([]))
    # A delivery left from before the handler 'tests.removed' was taken out of the code.
    async with committed_sessions() as session, session.begin():
        await session.execute(
            insert(DomainEventDelivery).values(event_id=event_id, handler='tests.removed')
        )

    assert await dispatch_events(committed_sessions, HandlerRegistry([])) == 1

    [delivery] = await _fetch_deliveries(committed_sessions)
    assert delivery.last_error == "No handler is registered as 'tests.removed'"
    assert delivery.dead_lettered_at is not None
    assert await dispatch_events(committed_sessions, HandlerRegistry([])) == 0


async def test_two_dispatchers_running_together_handle_each_event_once(committed_sessions):
    times_handled: Counter[UUID] = Counter()

    async def count_event(session: AsyncSession, ctx: ChangeContext, event: DomainEvent) -> None:
        times_handled[event.event_id] += 1
        # Long enough that the two dispatchers are at work at the same time.
        await asyncio.sleep(0.01)

    registry = HandlerRegistry(
        [handler('tests.count_event', EventType.PRIVILEGE_ISSUED)(count_event)]
    )
    event_ids = [
        await _emit_event_about_kansas(committed_sessions, EventType.PRIVILEGE_ISSUED)
        for _ in range(20)
    ]

    attempted_by_each_dispatcher = await asyncio.gather(
        dispatch_events(committed_sessions, registry),
        dispatch_events(committed_sessions, registry),
    )

    assert sum(attempted_by_each_dispatcher) == 20
    assert times_handled == Counter(event_ids)


async def test_a_thousand_events_are_handled_in_under_a_minute(committed_sessions):
    """A floor on speed, not a target: 1,000 waiting events is far more than the pilot needs.

    The test fails when a change makes the dispatcher much slower, such as handling one event on
    each poll, which no behaviour test would catch. An alarm would report the same slowdown
    only once events were already late.
    """

    async def do_nothing(session: AsyncSession, ctx: ChangeContext, event: DomainEvent) -> None:
        return None

    registry = HandlerRegistry(
        [handler('tests.do_nothing', EventType.PRIVILEGE_ISSUED)(do_nothing)]
    )
    async with committed_sessions() as session, session.begin():
        system_user_context = await get_system_context(session)
        await session.execute(
            insert(DomainEvent),
            [
                {
                    'type': EventType.PRIVILEGE_ISSUED,
                    'aggregate_type': 'states',
                    'aggregate_key': 'KS',
                    'actor_user_id': system_user_context.user_id,
                }
                for _ in range(1000)
            ],
        )

    started = time.monotonic()
    while await dispatch_events(committed_sessions, registry):
        pass
    elapsed_seconds = time.monotonic() - started

    deliveries = await _fetch_deliveries(committed_sessions)
    assert [d.handled_at is not None for d in deliveries] == [True] * 1000
    assert elapsed_seconds < 60
