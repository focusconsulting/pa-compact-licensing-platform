"""The guard every route test runs under: a change must emit an event."""

from licensing_api.context import get_system_context
from licensing_api.repo import history
from licensing_api.repo.domain_event import EventType, emit_event
from tests.factories import make_issued_privilege
from tests.record_guard import RecordGuard


async def test_a_change_committed_without_an_event_is_a_violation(db_session):
    guard = RecordGuard(db_session)
    privilege = await make_issued_privilege(db_session)

    await history.write_history(
        db_session, await get_system_context(db_session), privilege, before=None
    )
    await db_session.commit()

    assert guard.violations == ['Committed privileges_history with no domain_events row']


async def test_a_change_committed_with_its_event_is_not_a_violation(db_session):
    guard = RecordGuard(db_session)
    privilege = await make_issued_privilege(db_session)
    system_context = await get_system_context(db_session)

    await history.write_history(db_session, system_context, privilege, before=None)
    await emit_event(db_session, system_context, EventType.PRIVILEGE_ISSUED, privilege)
    await db_session.commit()

    assert guard.violations == []


async def test_a_change_rolled_back_before_the_next_commit_is_not_a_violation(db_session):
    guard = RecordGuard(db_session)
    privilege = await make_issued_privilege(db_session)

    await history.write_history(
        db_session, await get_system_context(db_session), privilege, before=None
    )
    await db_session.rollback()
    await db_session.commit()

    assert guard.violations == []
