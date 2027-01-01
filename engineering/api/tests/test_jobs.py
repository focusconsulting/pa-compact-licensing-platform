"""Scheduled jobs: each run is recorded and logged with its outcome, which alarms watch."""

import logging
import re
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlmodel import col, select

from licensing_api import jobs
from licensing_api.jobs import Job, run_job
from licensing_api.repo.job_run import JobOutcome, JobRun


async def _fetch_job_runs(sessions: async_sessionmaker[AsyncSession]) -> list[JobRun]:
    async with sessions() as session:
        return list((await session.scalars(select(JobRun).order_by(col(JobRun.id)))).all())


async def _raise_state_feed_unreachable(session_factory: async_sessionmaker[AsyncSession]) -> None:
    raise RuntimeError('state feed unreachable')


async def _do_nothing(session_factory: async_sessionmaker[AsyncSession]) -> None:
    return None


async def test_a_job_is_called_with_the_session_factory_and_its_success_is_stored(
    committed_sessions,
):
    session_factories_given_to_the_job = []

    async def _record_the_session_factory_given(
        session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        session_factories_given_to_the_job.append(session_factory)

    outcome = await run_job(
        committed_sessions, Job('tests_record', _record_the_session_factory_given)
    )

    assert outcome is JobOutcome.SUCCEEDED
    assert session_factories_given_to_the_job == [committed_sessions]
    [run] = await _fetch_job_runs(committed_sessions)
    assert (run.job, run.outcome, run.error) == ('tests_record', 'succeeded', None)
    assert run.finished_at is not None and run.finished_at >= run.started_at


async def test_a_job_that_succeeds_logs_its_start_and_then_its_outcome(committed_sessions, caplog):
    with caplog.at_level(logging.INFO, logger='licensing_api.jobs'):
        await run_job(committed_sessions, Job('tests_record', _do_nothing))

    [run] = await _fetch_job_runs(committed_sessions)
    started_record, finished_record = caplog.records
    assert started_record.__dict__['job_run_id'] == run.id
    assert (finished_record.__dict__['job'], finished_record.__dict__['outcome']) == (
        'tests_record',
        'succeeded',
    )
    assert finished_record.__dict__['duration_ms'] >= 0


async def test_a_job_that_raises_is_stored_as_failed_with_its_error(committed_sessions):
    outcome = await run_job(committed_sessions, Job('tests_fail', _raise_state_feed_unreachable))

    assert outcome is JobOutcome.FAILED
    [run] = await _fetch_job_runs(committed_sessions)
    assert (run.job, run.outcome, run.error) == (
        'tests_fail',
        'failed',
        'RuntimeError: state feed unreachable',
    )


async def test_a_job_that_raises_logs_one_error_with_the_exception(committed_sessions, caplog):
    with caplog.at_level(logging.ERROR, logger='licensing_api.jobs'):
        await run_job(committed_sessions, Job('tests_fail', _raise_state_feed_unreachable))

    [record] = caplog.records
    assert (record.__dict__['job'], record.__dict__['outcome']) == ('tests_fail', 'failed')
    assert record.exc_info is not None


async def test_the_command_runs_the_named_job_and_exits_with_0(committed_sessions):
    assert await jobs.main(['run', 'heartbeat']) == 0

    [run] = await _fetch_job_runs(committed_sessions)
    assert (run.job, run.outcome) == ('heartbeat', 'succeeded')


async def test_the_command_exits_with_1_when_the_job_fails(committed_sessions, monkeypatch):
    monkeypatch.setattr(jobs, 'JOBS', (Job('tests_fail', _raise_state_feed_unreachable),))

    assert await jobs.main(['run', 'tests_fail']) == 1


async def test_the_command_exits_with_2_and_a_usage_error_for_an_unknown_job_name(capsys):
    with pytest.raises(SystemExit) as exit_info:
        await jobs.main(['run', 'no_such_job'])

    assert exit_info.value.code == 2
    assert "invalid choice: 'no_such_job'" in capsys.readouterr().err


_SCHEDULER_TF_PATH = (
    Path(__file__).parents[2] / 'infrastructure/iac/components/app/opentofu/scheduler.tf'
)


def test_every_job_has_a_schedule_in_opentofu():
    """A job is written here in Python but scheduled in the infrastructure code, and a job with no schedule never runs.

    Nothing else would report that, so this test reads ``scheduler.tf`` and compares the jobs
    it schedules with the jobs the code defines.
    """
    schedules = re.search(
        r'job_schedules = \{(.*?)\n  \}', _SCHEDULER_TF_PATH.read_text(), re.DOTALL
    )
    assert schedules is not None, 'scheduler.tf no longer defines local.job_schedules'

    scheduled_job_names = set(re.findall(r'^\s*(\w+)\s*=', schedules.group(1), re.MULTILINE))

    assert scheduled_job_names == {job.name for job in jobs.JOBS}
