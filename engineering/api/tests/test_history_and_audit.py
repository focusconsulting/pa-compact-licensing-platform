"""history.write_history and audit_log.write_audit_entry (ADR-0005, ADR-0008, ADR-0009)."""

from datetime import datetime, timezone

import pytest
from sqlalchemy import func, select
from sqlmodel import col

from licensing_api.context import ChangeContext, get_system_context
from licensing_api.repo import audit_log, history
from licensing_api.repo.history import PrivilegeHistory, StateHistory
from licensing_api.repo.state import State
from tests.factories import get_system_user_id, make_issued_privilege, make_user


async def test_history_of_a_new_row_holds_every_field_with_a_value_and_no_previous(db_session):
    privilege = await make_issued_privilege(db_session)

    row = await history.write_history(
        db_session, await get_system_context(db_session), privilege, before=None
    )

    assert isinstance(row, PrivilegeHistory)
    assert (row.entity_id, row.previous, row.removed, row.changed_by) == (
        privilege.id,
        None,
        None,
        await get_system_user_id(db_session),
    )
    assert row.updated is not None
    assert row.updated == {
        name: value
        for name, value in history.snapshot_entity(privilege).items()
        if value is not None
    }
    # One field checked by value, and one of the created and updated columns, which history leaves out.
    assert row.updated['privilege_number'] == privilege.privilege_number
    assert 'created_by' not in row.updated


async def test_history_of_a_change_holds_the_whole_row_before_and_only_the_changed_fields(
    db_session,
):
    user = await make_user(db_session)
    privilege = await make_issued_privilege(db_session)
    before = history.snapshot_entity(privilege)
    effective = datetime(2026, 8, 1, tzinfo=timezone.utc)

    privilege.deactivation_note = 'Reported by the state.'
    row = await history.write_history(
        db_session,
        ChangeContext(user.id, 'req-2'),
        privilege,
        before=before,
        effective_at=effective,
    )

    assert row is not None
    assert (row.previous, row.updated, row.removed, row.changed_by, row.effective_at) == (
        before,
        {'deactivation_note': 'Reported by the state.'},
        None,
        user.id,
        effective,
    )


async def test_history_records_a_field_cleared_to_null_as_removed_with_its_old_value(db_session):
    privilege = await make_issued_privilege(db_session, deactivation_note='Temporary.')
    before = history.snapshot_entity(privilege)

    privilege.deactivation_note = None
    row = await history.write_history(
        db_session, await get_system_context(db_session), privilege, before=before
    )

    assert row is not None
    assert (row.updated, row.removed) == (None, {'deactivation_note': 'Temporary.'})


async def test_history_writes_nothing_when_nothing_changed(db_session):
    privilege = await make_issued_privilege(db_session)

    row = await history.write_history(
        db_session,
        await get_system_context(db_session),
        privilege,
        before=history.snapshot_entity(privilege),
    )

    assert row is None
    count = await db_session.scalar(
        select(func.count())
        .select_from(PrivilegeHistory)
        .where(col(PrivilegeHistory.entity_id) == privilege.id)
    )
    assert count == 0


async def test_history_keys_a_state_by_code(db_session):
    state = await db_session.get(State, 'KS')
    assert state is not None
    before = history.snapshot_entity(state)

    state.practice_requirements_url = 'https://example.gov/ks'
    row = await history.write_history(
        db_session, await get_system_context(db_session), state, before=before
    )

    assert isinstance(row, StateHistory)
    assert (row.state_code, row.updated) == (
        'KS',
        {'practice_requirements_url': 'https://example.gov/ks'},
    )


async def _fetch_kansas_history(db_session) -> list[StateHistory]:
    statement = select(StateHistory).where(col(StateHistory.state_code) == 'KS')
    return list((await db_session.scalars(statement)).all())


async def test_setting_fields_with_history_records_only_the_fields_that_differ(db_session):
    user = await make_user(db_session)
    kansas = await db_session.get_one(State, 'KS')

    await history.set_fields_with_history(
        db_session,
        ChangeContext(user.id, 'req-3'),
        kansas,
        {
            'practice_requirements_url': 'https://example.gov/ks',
            'jurisprudence_requirement': kansas.jurisprudence_requirement,
        },
    )

    rows = await _fetch_kansas_history(db_session)
    assert [(row.updated, row.changed_by) for row in rows] == [
        ({'practice_requirements_url': 'https://example.gov/ks'}, user.id)
    ]
    assert kansas.updated_by == user.id


async def test_setting_fields_that_already_hold_their_values_writes_nothing(db_session):
    user = await make_user(db_session)
    kansas = await db_session.get_one(State, 'KS')
    updated_by = kansas.updated_by

    await history.set_fields_with_history(
        db_session,
        ChangeContext(user.id, 'req-4'),
        kansas,
        {'jurisprudence_requirement': kansas.jurisprudence_requirement},
    )

    assert await _fetch_kansas_history(db_session) == []
    assert kansas.updated_by == updated_by


async def test_history_rejects_an_entity_without_a_history_table(db_session):
    user = await make_user(db_session)

    with pytest.raises(ValueError, match='no history table'):
        await history.write_history(
            db_session, await get_system_context(db_session), user, before=None
        )


async def test_audit_records_an_action_on_a_row_by_its_id(db_session):
    user = await make_user(db_session)
    privilege = await make_issued_privilege(db_session)

    entry = await audit_log.write_audit_entry(
        db_session,
        ChangeContext(user.id, 'req-3'),
        'privilege.deactivated',
        privilege,
        before={'administrator_status': 'active'},
        after={'administrator_status': 'inactive'},
        reason='Court order.',
    )

    assert (
        entry.entity_type,
        entry.entity_id,
        entry.entity_key,
        entry.actor_user_id,
        entry.action,
        entry.before,
        entry.after,
        entry.reason,
        entry.request_id,
    ) == (
        'privileges',
        privilege.id,
        None,
        user.id,
        'privilege.deactivated',
        {'administrator_status': 'active'},
        {'administrator_status': 'inactive'},
        'Court order.',
        'req-3',
    )


async def test_audit_records_an_action_on_a_state_by_its_code(db_session):
    state = await db_session.get(State, 'KS')
    assert state is not None

    entry = await audit_log.write_audit_entry(
        db_session, await get_system_context(db_session), 'state.configured', state
    )

    assert (entry.entity_type, entry.entity_id, entry.entity_key, entry.before, entry.after) == (
        'states',
        None,
        'KS',
        None,
        None,
    )


async def test_audit_rejects_an_action_not_named_entity_dot_verb(db_session):
    state = await db_session.get(State, 'KS')
    assert state is not None

    with pytest.raises(ValueError, match='<entity>.<verb>'):
        await audit_log.write_audit_entry(
            db_session, await get_system_context(db_session), 'Revealed SSN', state
        )
