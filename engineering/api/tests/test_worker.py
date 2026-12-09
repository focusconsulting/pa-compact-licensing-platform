"""The Worker process: runs the dispatcher until it is told to stop."""

import asyncio
import logging
import signal
import time
from collections import Counter
from datetime import timedelta
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from licensing_api import worker
from licensing_api.context import ChangeContext, get_system_context
from licensing_api.events import HandlerRegistry, handler
from licensing_api.repo.domain_event import DomainEvent, EventType, emit_event
from licensing_api.repo.state import State
from licensing_api.worker import run_worker
from tests.conftest import TEST_SETTINGS

_EVENT_COUNT = 1000
_ONE_MINUTE = timedelta(minutes=1)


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
