"""The Worker process: runs the dispatcher until it is told to stop, and logs how long the oldest waiting event has waited."""

import asyncio
import logging
import signal
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from uuid import UUID

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlmodel import col

from licensing_api import worker
from licensing_api.context import ChangeContext, get_system_context
from licensing_api.events import HandlerRegistry, handler
from licensing_api.repo.domain_event import DomainEvent, DomainEventDelivery, EventType, emit_event
from licensing_api.repo.state import State
from licensing_api.worker import (
    get_oldest_waiting_event_time,
    log_oldest_waiting_event_age,
    run_worker,
)
from tests.conftest import TEST_SETTINGS

_EVENT_COUNT = 1000
_ONE_MINUTE = timedelta(minutes=1)
_EVENT_RECORDED_AT = datetime(2026, 11, 2, 12, 0, tzinfo=timezone.utc)
_AGE_LOG_MESSAGE = 'Oldest waiting event age'


async def _record_event_about_kansas(
    sessions: async_sessionmaker[AsyncSession],
    *,
    occurred_at: datetime,
    dispatched_at: datetime | None,
) -> UUID:
    """Commit an event about the state of Kansas with these times, and return its event ID.

    ``dispatched_at`` is when the Worker created the event's deliveries, or None when it has
    not yet.
    """
    async with sessions() as session, session.begin():
        ctx = await get_system_context(session)
        state = await session.get(State, 'KS')
        assert state is not None
        event = await emit_event(session, ctx, EventType.PRIVILEGE_ISSUED, state)
        await session.execute(
            update(DomainEvent)
            .where(col(DomainEvent.id) == event.id)
            .values(occurred_at=occurred_at, dispatched_at=dispatched_at)
        )
        return event.event_id


async def _record_delivery(
    sessions: async_sessionmaker[AsyncSession],
    event_id: UUID,
    *,
    handled_at: datetime | None = None,
    dead_lettered_at: datetime | None = None,
) -> None:
    """Commit one handler's delivery of the event: succeeded at ``handled_at``, given up on at ``dead_lettered_at``, or still to run when both are None."""
    async with sessions() as session, session.begin():
        session.add(
            DomainEventDelivery(
                event_id=event_id,
                handler='tests.send_email',
                handled_at=handled_at,
                dead_lettered_at=dead_lettered_at,
            )
        )


async def test_two_workers_handle_a_thousand_events_in_under_a_minute_each_event_once(
    committed_sessions, storage
):
    """A floor on the speed of two whole Workers running together, not a target: 1,000 waiting events is far more than the pilot needs.

    The test fails when a change makes the Worker much slower, such as handling one event on
    each poll, which no behaviour test would catch. An alarm would report the same slowdown
    only once events were already late.
    """
    async with committed_sessions() as session, session.begin():
        ctx = await get_system_context(session)
        state = await session.get(State, 'KS')
        assert state is not None
        for _ in range(_EVENT_COUNT):
            await emit_event(session, ctx, EventType.PRIVILEGE_ISSUED, state)

    times_handled: Counter[UUID] = Counter()
    stop = asyncio.Event()

    async def count_event_and_stop_after_the_last(
        session: AsyncSession, ctx: ChangeContext, event: DomainEvent
    ) -> None:
        times_handled[event.event_id] += 1
        if sum(times_handled.values()) == _EVENT_COUNT:
            stop.set()

    registry = HandlerRegistry(
        [
            handler('tests.count_event', EventType.PRIVILEGE_ISSUED)(
                count_event_and_stop_after_the_last
            )
        ]
    )
    # The Workers stop themselves after the last event. The timeout fails the test if they take
    # longer than the minute allowed.
    await asyncio.wait_for(
        asyncio.gather(
            run_worker(committed_sessions, registry, TEST_SETTINGS, storage, stop),
            run_worker(committed_sessions, registry, TEST_SETTINGS, storage, stop),
        ),
        timeout=_ONE_MINUTE.total_seconds(),
    )

    assert len(times_handled) == _EVENT_COUNT
    assert set(times_handled.values()) == {1}


async def test_a_worker_with_nothing_to_do_waits_the_poll_interval_then_stops_when_told(
    committed_sessions, storage, caplog
):
    stop = asyncio.Event()
    polls = 0
    idle_poll_interval = timedelta(milliseconds=50)

    async def find_nothing_and_stop_on_the_second_poll(*args: object, **kwargs: object) -> int:
        nonlocal polls
        polls += 1
        if polls == 2:
            stop.set()
        return 0

    with (
        caplog.at_level(logging.INFO, logger='licensing_api.worker'),
        pytest.MonkeyPatch.context() as patch,
    ):
        patch.setattr(worker, 'dispatch_events', find_nothing_and_stop_on_the_second_poll)
        started = time.monotonic()
        await run_worker(
            committed_sessions,
            HandlerRegistry([]),
            TEST_SETTINGS,
            storage,
            stop,
            idle_poll_interval=idle_poll_interval,
        )

    assert polls == 2
    # One wait, between the first poll and the second.
    assert time.monotonic() - started >= idle_poll_interval.total_seconds()
    assert [record.getMessage() for record in caplog.records] == [
        'Worker started',
        _AGE_LOG_MESSAGE,
        'Worker stopped',
    ]


@pytest.mark.parametrize('stop_signal', [signal.SIGTERM, signal.SIGINT], ids=['sigterm', 'sigint'])
async def test_the_worker_process_stops_on_sigterm_or_sigint(
    committed_sessions, caplog, stop_signal
):
    with caplog.at_level(logging.INFO, logger='licensing_api.worker'):
        running = asyncio.create_task(worker.main())
        while not any(record.getMessage() == 'Worker started' for record in caplog.records):
            await asyncio.sleep(0.01)
        signal.raise_signal(stop_signal)
        await asyncio.wait_for(running, timeout=5)

    assert caplog.records[-1].getMessage() == 'Worker stopped'
    # Removed on exit, so the next signal reaches the default handler again.
    assert not asyncio.get_running_loop().remove_signal_handler(stop_signal)


async def test_the_worker_calls_send_pending_notifications(
    committed_sessions, storage, monkeypatch
):
    """Sending itself is tested in test_send_pending_notifications.py. This checks that the Worker's loop includes it."""
    send_was_called = asyncio.Event()

    async def record_the_call(*args: object, **kwargs: object) -> int:
        if send_was_called.is_set():
            return 0
        send_was_called.set()
        return 1

    monkeypatch.setattr(worker, 'send_pending_notifications', record_the_call)
    stop = asyncio.Event()
    running = asyncio.create_task(
        run_worker(committed_sessions, HandlerRegistry([]), TEST_SETTINGS, storage, stop)
    )
    # Raises TimeoutError, failing the test, if the Worker never calls it.
    await asyncio.wait_for(send_was_called.wait(), timeout=5)
    stop.set()
    await asyncio.wait_for(running, timeout=5)

    assert send_was_called.is_set()


@pytest.mark.parametrize(
    ('stuck_step', 'other_loops_step'),
    [
        ('dispatch_events', 'check_document_scans'),
        ('check_document_scans', 'send_pending_notifications'),
    ],
    ids=['event_delivery_is_stuck', 'scan_checking_is_stuck'],
)
async def test_a_step_that_hangs_in_one_worker_loop_does_not_stop_the_other_loop(
    committed_sessions, storage, monkeypatch, stuck_step, other_loops_step
):
    """The Worker delivers events and sends email in one loop, and checks document scans in another, so that a hang in one does not hold up the other."""
    release_the_stuck_step = asyncio.Event()
    other_step_ran_twice = asyncio.Event()
    other_step_runs = 0

    async def hang_until_released(*args: object, **kwargs: object) -> int:
        await release_the_stuck_step.wait()
        return 0

    async def count_runs(*args: object, **kwargs: object) -> int:
        # Waits for a second run. If both steps shared one loop, this step could still run once
        # before the stuck step blocked the loop.
        nonlocal other_step_runs
        other_step_runs += 1
        if other_step_runs == 2:
            other_step_ran_twice.set()
        return 0

    monkeypatch.setattr(worker, stuck_step, hang_until_released)
    monkeypatch.setattr(worker, other_loops_step, count_runs)
    stop = asyncio.Event()
    running = asyncio.create_task(
        run_worker(
            committed_sessions,
            HandlerRegistry([]),
            TEST_SETTINGS,
            storage,
            stop,
            idle_poll_interval=timedelta(milliseconds=10),
        )
    )
    # Raises TimeoutError, failing the test, if the other loop is held up.
    await asyncio.wait_for(other_step_ran_twice.wait(), timeout=5)
    stop.set()
    release_the_stuck_step.set()
    await asyncio.wait_for(running, timeout=5)

    assert other_step_ran_twice.is_set()


async def test_a_running_worker_logs_the_oldest_waiting_event_age_again_after_each_interval(
    committed_sessions, storage, caplog, monkeypatch
):
    """The alarm on events that wait too long needs a steady series of ages to read."""
    monkeypatch.setattr(worker, 'WAITING_EVENT_AGE_LOG_INTERVAL', timedelta(milliseconds=10))
    stop = asyncio.Event()

    def count_age_log_lines() -> int:
        return sum(record.getMessage() == _AGE_LOG_MESSAGE for record in caplog.records)

    async def wait_for_a_second_age_log_line() -> None:
        while count_age_log_lines() < 2:
            await asyncio.sleep(0.01)

    with caplog.at_level(logging.INFO, logger='licensing_api.worker'):
        running = asyncio.create_task(
            run_worker(committed_sessions, HandlerRegistry([]), TEST_SETTINGS, storage, stop)
        )
        # Raises TimeoutError, failing the test, if the Worker logs the age only once.
        await asyncio.wait_for(wait_for_a_second_age_log_line(), timeout=5)
        stop.set()
        await asyncio.wait_for(running, timeout=5)

    # At least two: the Worker may log a third before it stops.
    assert count_age_log_lines() >= 2


async def test_no_event_is_waiting_when_none_is_recorded(committed_sessions):
    assert await get_oldest_waiting_event_time(committed_sessions) is None


async def test_an_event_the_worker_has_not_yet_given_deliveries_is_waiting(committed_sessions):
    await _record_event_about_kansas(
        committed_sessions, occurred_at=_EVENT_RECORDED_AT, dispatched_at=None
    )

    assert await get_oldest_waiting_event_time(committed_sessions) == _EVENT_RECORDED_AT


async def test_an_event_with_a_delivery_still_to_run_is_waiting(committed_sessions):
    """A delivery that failed and will be tried again is stored the same way as one not yet tried: neither succeeded nor given up on."""
    event_id = await _record_event_about_kansas(
        committed_sessions,
        occurred_at=_EVENT_RECORDED_AT,
        dispatched_at=_EVENT_RECORDED_AT + _ONE_MINUTE,
    )
    await _record_delivery(committed_sessions, event_id, handled_at=None, dead_lettered_at=None)

    assert await get_oldest_waiting_event_time(committed_sessions) == _EVENT_RECORDED_AT


async def test_an_event_whose_delivery_succeeded_is_not_waiting(committed_sessions):
    event_id = await _record_event_about_kansas(
        committed_sessions,
        occurred_at=_EVENT_RECORDED_AT,
        dispatched_at=_EVENT_RECORDED_AT + _ONE_MINUTE,
    )
    await _record_delivery(
        committed_sessions, event_id, handled_at=_EVENT_RECORDED_AT + _ONE_MINUTE
    )

    assert await get_oldest_waiting_event_time(committed_sessions) is None


async def test_an_event_whose_delivery_was_given_up_on_is_not_waiting(committed_sessions):
    """The Worker stops trying a delivery after its fifth failure, which has an alarm of its own."""
    event_id = await _record_event_about_kansas(
        committed_sessions,
        occurred_at=_EVENT_RECORDED_AT,
        dispatched_at=_EVENT_RECORDED_AT + _ONE_MINUTE,
    )
    await _record_delivery(
        committed_sessions, event_id, dead_lettered_at=_EVENT_RECORDED_AT + _ONE_MINUTE
    )

    assert await get_oldest_waiting_event_time(committed_sessions) is None


@pytest.mark.parametrize(
    ('undispatched_event_recorded_at', 'undelivered_event_recorded_at'),
    [
        (_EVENT_RECORDED_AT, _EVENT_RECORDED_AT + _ONE_MINUTE),
        (_EVENT_RECORDED_AT + _ONE_MINUTE, _EVENT_RECORDED_AT),
    ],
    ids=['the_event_without_deliveries_is_older', 'the_event_with_a_delivery_to_run_is_older'],
)
async def test_the_oldest_waiting_event_is_the_older_of_two_waiting_events(
    committed_sessions, undispatched_event_recorded_at, undelivered_event_recorded_at
):
    await _record_event_about_kansas(
        committed_sessions, occurred_at=undispatched_event_recorded_at, dispatched_at=None
    )
    undelivered_event_id = await _record_event_about_kansas(
        committed_sessions,
        occurred_at=undelivered_event_recorded_at,
        dispatched_at=undelivered_event_recorded_at,
    )
    await _record_delivery(committed_sessions, undelivered_event_id)

    assert await get_oldest_waiting_event_time(committed_sessions) == _EVENT_RECORDED_AT


async def test_the_logged_age_is_0_seconds_when_no_event_is_waiting(committed_sessions, caplog):
    with caplog.at_level(logging.INFO, logger='licensing_api.worker'):
        await log_oldest_waiting_event_age(committed_sessions)

    [record] = caplog.records
    assert record.getMessage() == _AGE_LOG_MESSAGE
    assert record.__dict__['oldest_waiting_event_age_seconds'] == 0


async def test_the_logged_age_is_1200_seconds_for_an_event_that_has_waited_20_minutes(
    committed_sessions, caplog, monkeypatch
):
    await _record_event_about_kansas(
        committed_sessions, occurred_at=_EVENT_RECORDED_AT, dispatched_at=None
    )
    monkeypatch.setattr(worker, 'utc_now', lambda: _EVENT_RECORDED_AT + timedelta(minutes=20))

    with caplog.at_level(logging.INFO, logger='licensing_api.worker'):
        await log_oldest_waiting_event_age(committed_sessions)

    [record] = caplog.records
    assert record.__dict__['oldest_waiting_event_age_seconds'] == 1200
