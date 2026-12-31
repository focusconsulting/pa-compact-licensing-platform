"""The tables every other table refers to, and the column conventions (ADR-0005 to ADR-0008)."""

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from licensing_api.logging_config import _mask_sensitive_values
from licensing_api.repo.audit_log import AuditLogEntry
from licensing_api.repo.reference import DenialScope, RefAdverseActionType, RefDenialReason
from licensing_api.repo.state import State
from licensing_api.repo.user import User
from tests.factories import assert_database_rejects, get_system_user_id, make_user

_CREATED_LONG_AGO = datetime(2020, 1, 1, tzinfo=timezone.utc)


async def test_insert_copies_created_columns_into_updated_columns(db_session):
    user = await make_user(db_session)

    assert user.updated_at == user.created_at
    assert user.updated_by == user.created_by


async def test_update_stamps_updated_at(db_session):
    user = await make_user(db_session, created_at=_CREATED_LONG_AGO)

    user.given_name = 'Renamed'
    user.updated_by = user.created_by
    await db_session.flush()
    await db_session.refresh(user)

    assert user.updated_at is not None
    assert user.updated_at > _CREATED_LONG_AGO


async def test_the_system_user_is_inactive_and_created_by_itself(db_session):
    # The Worker and scheduled jobs write as the system user. Nobody signs in as it.
    system_id = await get_system_user_id(db_session)
    system_user = await db_session.get(User, system_id)

    assert system_user is not None
    assert (system_user.is_active, system_user.created_by) == (False, system_id)


async def test_role_accepts_state_admin(db_session):
    user = await make_user(db_session, role='state_admin', state_code='KS')

    assert user.role == 'state_admin'


async def test_role_rejects_unknown_role(db_session):
    user = await make_user(db_session)

    await assert_database_rejects(
        db_session, "UPDATE users SET role = 'superuser' WHERE id = :id", {'id': user.id}
    )


async def test_permissions_default_to_empty_object(db_session):
    user = await make_user(db_session)

    assert user.permissions == {}


async def test_permissions_rejects_a_json_array(db_session):
    user = await make_user(db_session)

    await assert_database_rejects(
        db_session, "UPDATE users SET permissions = '[]'::jsonb WHERE id = :id", {'id': user.id}
    )


async def test_a_user_with_an_unknown_state_code_is_rejected(db_session):
    await assert_database_rejects(
        db_session,
        'INSERT INTO users (email, role, state_code, is_active, created_by) '
        "VALUES ('zz@example.com', 'state_staff', 'ZZ', TRUE, :system_user_id)",
        {'system_user_id': await get_system_user_id(db_session)},
    )


async def test_audit_log_rejects_update(db_session):
    entry = AuditLogEntry(action='test.created', entity_type='test')
    db_session.add(entry)
    await db_session.flush()

    await assert_database_rejects(
        db_session, "UPDATE audit_log SET action = 'changed' WHERE id = :id", {'id': entry.id}
    )


async def test_audit_log_rejects_delete(db_session):
    entry = AuditLogEntry(action='test.created', entity_type='test')
    db_session.add(entry)
    await db_session.flush()

    await assert_database_rejects(
        db_session, 'DELETE FROM audit_log WHERE id = :id', {'id': entry.id}
    )


async def test_audit_log_accepts_an_update_in_a_transaction_marked_as_expungement(db_session):
    # Expungement, the permanent erasure of a record on legal order, is the one case where
    # stored values are redacted (ADR-0008). A transaction marks itself as an expungement with
    # SET LOCAL app.expunge = 'on'. test_audit_log_rejects_update shows that any other
    # transaction is refused.
    entry = AuditLogEntry(action='test.created', entity_type='test', reason='to be expunged')
    db_session.add(entry)
    await db_session.flush()

    await db_session.execute(text("SET LOCAL app.expunge = 'on'"))
    await db_session.execute(
        text("UPDATE audit_log SET reason = 'redacted' WHERE id = :id"), {'id': entry.id}
    )
    await db_session.refresh(entry)

    assert entry.reason == 'redacted'


def _utc_datetime(year: int, month: int, day: int, hour: int, minute: int) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=timezone.utc)


async def _fetch_compact_date_at(db_session: AsyncSession, instant: datetime) -> date:
    """Return what the database function ``compact_date_at`` gives for ``instant``: the calendar day in the compact's time zone."""
    result = await db_session.execute(
        text('SELECT compact_date_at(:instant)'), {'instant': instant}
    )
    return result.scalar_one()


async def test_compact_date_at_changes_day_at_midnight_in_new_york(db_session):
    # 03:30 UTC on 8 October is 23:30 on 7 October in New York (EDT, UTC-4).
    assert await _fetch_compact_date_at(db_session, _utc_datetime(2026, 10, 8, 3, 30)) == date(
        2026, 10, 7
    )
    # 04:30 UTC is 00:30 on 8 October in New York.
    assert await _fetch_compact_date_at(db_session, _utc_datetime(2026, 10, 8, 4, 30)) == date(
        2026, 10, 8
    )


async def test_compact_date_at_follows_daylight_saving(db_session):
    # 04:30 UTC on 8 January is 23:30 on 7 January in New York (EST, UTC-5). In October, in the
    # test above, 04:30 UTC is already the next day.
    assert await _fetch_compact_date_at(db_session, _utc_datetime(2026, 1, 8, 4, 30)) == date(
        2026, 1, 7
    )


async def test_compact_date_at_follows_the_time_zone_setting(db_session):
    await db_session.execute(
        text("UPDATE compact_settings SET time_zone = 'UTC', updated_by = :system_user_id"),
        {'system_user_id': await get_system_user_id(db_session)},
    )

    assert await _fetch_compact_date_at(db_session, _utc_datetime(2026, 10, 8, 3, 30)) == date(
        2026, 10, 8
    )


async def test_compact_today_is_today_in_new_york(db_session):
    result = await db_session.execute(text('SELECT compact_today()'))

    assert result.scalar_one() == datetime.now(ZoneInfo('America/New_York')).date()


async def test_a_second_compact_settings_row_is_rejected(db_session):
    # The migrations insert the one row, with id 1.
    await assert_database_rejects(
        db_session,
        'INSERT INTO compact_settings (id, created_by) VALUES (2, :system_user_id)',
        {'system_user_id': await get_system_user_id(db_session)},
    )


async def test_all_56_jurisdictions_are_seeded(db_session):
    total = await db_session.execute(select(func.count()).select_from(State))

    # The 50 states, the District of Columbia, and five territories.
    assert total.scalar_one() == 56


async def test_no_jurisdiction_is_seeded_as_a_member(db_session):
    members = await db_session.execute(select(col(State.code)).where(col(State.is_member)))

    assert list(members.scalars()) == []


async def test_making_a_state_that_is_not_a_member_live_is_rejected(db_session):
    await db_session.execute(text("UPDATE states SET is_member = FALSE WHERE code = 'KS'"))

    await assert_database_rejects(
        db_session,
        "UPDATE states SET is_live = TRUE, can_be_qualifying_license_state = TRUE WHERE code = 'KS'",
    )


async def test_making_a_member_that_can_be_a_state_of_qualifying_license_live_is_accepted(
    db_session,
):
    await db_session.execute(
        text(
            "UPDATE states SET is_member = TRUE, can_be_qualifying_license_state = TRUE WHERE code = 'KS'"
        )
    )

    await db_session.execute(text("UPDATE states SET is_live = TRUE WHERE code = 'KS'"))

    kansas = await db_session.get_one(State, 'KS')
    await db_session.refresh(kansas)
    assert (kansas.is_member, kansas.is_live, kansas.can_be_qualifying_license_state) == (
        True,
        True,
        True,
    )


async def test_making_a_member_that_cannot_be_a_state_of_qualifying_license_live_is_rejected(
    db_session,
):
    # ``can_be_qualifying_license_state`` is the column that says whether a state can be a state of qualifying license.
    await db_session.execute(
        text(
            "UPDATE states SET is_member = TRUE, can_be_qualifying_license_state = FALSE WHERE code = 'KS'"
        )
    )

    await assert_database_rejects(db_session, "UPDATE states SET is_live = TRUE WHERE code = 'KS'")


async def test_a_jurisprudence_requirement_rejects_an_unknown_value(db_session):
    await assert_database_rejects(
        db_session, "UPDATE states SET jurisprudence_requirement = 'exam' WHERE code = 'KS'"
    )


async def test_adverse_action_types_are_seeded_from_the_model_legislation(db_session):
    result = await db_session.execute(select(col(RefAdverseActionType.code)))

    assert set(result.scalars()) == {
        'license_denial',
        'censure',
        'revocation',
        'suspension',
        'probation',
        'monitoring',
        'practice_restriction',
        'other',
    }


async def test_denial_reasons_are_seeded_for_eligibility_decisions_and_for_privilege_decisions(
    db_session,
):
    result = await db_session.execute(select(col(RefDenialReason.applies_to)).distinct())

    assert set(result.scalars()) == {DenialScope.ELIGIBILITY, DenialScope.PRIVILEGE}


async def test_a_sent_notification_without_a_sent_time_is_rejected(db_session):
    await assert_database_rejects(
        db_session,
        'INSERT INTO notifications (template, recipient_email, idempotency_key, status, created_by) '
        "VALUES ('welcome', 'pa@example.com', 'key-1', 'sent', :system_user_id)",
        {'system_user_id': await get_system_user_id(db_session)},
    )


async def test_a_delivery_for_an_event_that_does_not_exist_is_rejected(db_session):
    await assert_database_rejects(
        db_session,
        'INSERT INTO domain_event_deliveries (event_id, handler) '
        "VALUES (gen_random_uuid(), 'notify_pa')",
    )


def test_an_ssn_and_its_last_four_digits_are_masked_in_logs():
    assert _mask_sensitive_values({'ssn': '123-45-6789', 'ssn_last4': '6789', 'name': 'A'}) == {
        'ssn': '****',
        'ssn_last4': '****',
        'name': 'A',
    }


async def test_a_licensee_user_is_accepted_without_a_state(db_session):
    user = await make_user(db_session, role='licensee', state_code=None)

    assert user.state_code is None


async def test_a_state_staff_user_without_a_state_is_rejected(db_session):
    await assert_database_rejects(
        db_session,
        'INSERT INTO users (email, role, state_code, is_active, created_by) '
        "VALUES ('staff@example.com', 'state_staff', NULL, TRUE, :system_user_id)",
        {'system_user_id': await get_system_user_id(db_session)},
    )


async def test_an_event_about_a_state_is_accepted_with_the_state_code_as_its_key(db_session):
    # An event names the record it is about by a numeric id or, for a state, by a text key.
    result = await db_session.execute(
        text(
            'INSERT INTO domain_events (type, aggregate_type, aggregate_key) '
            "VALUES ('state.configured', 'state', 'KS') RETURNING aggregate_id, aggregate_key"
        )
    )

    assert result.one() == (None, 'KS')


async def test_an_event_with_neither_an_id_nor_a_key_is_rejected(db_session):
    await assert_database_rejects(
        db_session,
        "INSERT INTO domain_events (type, aggregate_type) VALUES ('state.configured', 'state')",
    )


async def test_an_event_with_both_an_id_and_a_key_is_rejected(db_session):
    await assert_database_rejects(
        db_session,
        'INSERT INTO domain_events (type, aggregate_type, aggregate_id, aggregate_key) '
        "VALUES ('state.configured', 'state', 1, 'KS')",
    )


async def test_an_audit_entry_with_both_an_id_and_a_key_is_rejected(db_session):
    await assert_database_rejects(
        db_session,
        'INSERT INTO audit_log (action, entity_type, entity_id, entity_key) '
        "VALUES ('state.updated', 'state', 1, 'KS')",
    )


async def test_every_foreign_key_except_the_audit_columns_is_indexed(db_session):
    # Audit columns are written on every row and never looked up, so they are left unindexed (ADR-0005).
    result = await db_session.execute(
        text(
            "SELECT rel.relname || '.' || att.attname "
            'FROM pg_constraint con '
            'JOIN pg_class rel ON rel.oid = con.conrelid '
            'JOIN pg_attribute att ON att.attrelid = con.conrelid AND att.attnum = con.conkey[1] '
            "WHERE con.contype = 'f' AND con.connamespace = 'public'::regnamespace "
            "AND att.attname NOT IN ('created_by', 'updated_by', 'changed_by') "
            'AND NOT EXISTS (SELECT 1 FROM pg_index i '
            'WHERE i.indrelid = con.conrelid AND i.indkey[0] = con.conkey[1])'
        )
    )

    assert list(result.scalars()) == []
