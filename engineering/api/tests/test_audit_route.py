"""GET /api/commission/audit: the Commission reads the audit log."""

from datetime import datetime, timedelta, timezone
from typing import NamedTuple

from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from licensing_api.repo.audit_log import AuditLogEntry
from licensing_api.repo.privilege import Privilege
from licensing_api.repo.user import User
from tests.factories import make_issued_privilege, make_user
from tests.route_helpers import run_on_app_event_loop

_AUDIT_LOG_ENDPOINT = '/api/commission/audit'


class AuditLogActors(NamedTuple):
    """The two users whose actions ``_insert_audit_entries`` records, and the privilege one of them read."""

    ks_state_staff: User
    compact_admin: User
    privilege: Privilege


async def _insert_audit_entries(session: AsyncSession) -> AuditLogActors:
    """Insert three audit entries an hour apart, from midnight UTC on 2026-10-01, and return who they are about.

    In order: Kansas staff reveal an SSN on a privilege (request ``req-a``), a Commission staff member
    changes the Kansas staff member's permissions (``req-b``), and Kansas staff view Kansas
    (``req-c``).
    """
    ks_state_staff = await make_user(session, role='state_staff', state_code='KS')
    compact_admin = await make_user(session, role='compact_admin')
    privilege = await make_issued_privilege(session)
    first_occurred_at = datetime(2026, 10, 1, tzinfo=timezone.utc)
    # Inserted directly: audit_log.write_audit_entry stamps the current time, and the log is append-only.
    session.add_all(
        [
            AuditLogEntry(
                occurred_at=first_occurred_at,
                actor_user_id=ks_state_staff.id,
                action='ssn.revealed',
                entity_type='privileges',
                entity_id=privilege.id,
                reason='Case 12',
                request_id='req-a',
            ),
            AuditLogEntry(
                occurred_at=first_occurred_at + timedelta(hours=1),
                actor_user_id=compact_admin.id,
                action='user.permissions_changed',
                entity_type='users',
                entity_id=ks_state_staff.id,
                before={'KS': []},
                after={'KS': ['read_ssn']},
                request_id='req-b',
            ),
            AuditLogEntry(
                occurred_at=first_occurred_at + timedelta(hours=2),
                actor_user_id=ks_state_staff.id,
                action='state.viewed',
                entity_type='states',
                entity_key='KS',
                request_id='req-c',
            ),
        ]
    )
    await session.flush()
    return AuditLogActors(ks_state_staff, compact_admin, privilege)


def _list_audit_entry_request_ids(client: TestClient, headers: dict, **params: object) -> list[str]:
    """Return the request ID of each audit entry the endpoint lists for these query parameters, in the order listed."""
    response = client.get(_AUDIT_LOG_ENDPOINT, headers=headers, params=params)
    assert response.status_code == 200, response.json()
    return [entry['request_id'] for entry in response.json()['data']]


def test_a_compact_admin_reads_audit_entries_newest_first(client, auth_header, route_db_session):
    actors = run_on_app_event_loop(client, lambda: _insert_audit_entries(route_db_session))

    response = client.get(_AUDIT_LOG_ENDPOINT, headers=auth_header(actors.compact_admin.email))

    assert (response.status_code, response.json()) == (
        200,
        {
            'data': [
                {
                    'occurred_at': '2026-10-01T02:00:00Z',
                    'action': 'state.viewed',
                    'entity_type': 'states',
                    'entity_id': None,
                    'entity_key': 'KS',
                    'actor_email': actors.ks_state_staff.email,
                    'reason': None,
                    'request_id': 'req-c',
                    'before': None,
                    'after': None,
                },
                {
                    'occurred_at': '2026-10-01T01:00:00Z',
                    'action': 'user.permissions_changed',
                    'entity_type': 'users',
                    'entity_id': actors.ks_state_staff.id,
                    'entity_key': None,
                    'actor_email': actors.compact_admin.email,
                    'reason': None,
                    'request_id': 'req-b',
                    'before': {'KS': []},
                    'after': {'KS': ['read_ssn']},
                },
                {
                    'occurred_at': '2026-10-01T00:00:00Z',
                    'action': 'ssn.revealed',
                    'entity_type': 'privileges',
                    'entity_id': actors.privilege.id,
                    'entity_key': None,
                    'actor_email': actors.ks_state_staff.email,
                    'reason': 'Case 12',
                    'request_id': 'req-a',
                    'before': None,
                    'after': None,
                },
            ],
            # 25 is the page size when the request gives none.
            'page': {'number': 1, 'size': 25, 'total': 3},
        },
    )


def test_filtering_by_actor_email_returns_only_entries_by_that_actor(
    client, auth_header, route_db_session
):
    actors = run_on_app_event_loop(client, lambda: _insert_audit_entries(route_db_session))

    request_ids = _list_audit_entry_request_ids(
        client,
        auth_header(actors.compact_admin.email),
        actor_email=actors.ks_state_staff.email,
    )

    assert request_ids == ['req-c', 'req-a']


def test_filtering_by_actor_email_and_action_returns_entries_that_match_both(
    client, auth_header, route_db_session
):
    actors = run_on_app_event_loop(client, lambda: _insert_audit_entries(route_db_session))

    request_ids = _list_audit_entry_request_ids(
        client,
        auth_header(actors.compact_admin.email),
        actor_email=actors.ks_state_staff.email,
        action='ssn.revealed',
    )

    assert request_ids == ['req-a']


def test_filtering_by_entity_type_and_key_returns_entries_that_match_both(
    client, auth_header, route_db_session
):
    actors = run_on_app_event_loop(client, lambda: _insert_audit_entries(route_db_session))

    request_ids = _list_audit_entry_request_ids(
        client, auth_header(actors.compact_admin.email), entity_type='states', entity_key='KS'
    )

    assert request_ids == ['req-c']


def test_filtering_by_entity_id_returns_only_entries_about_that_entity(
    client, auth_header, route_db_session
):
    actors = run_on_app_event_loop(client, lambda: _insert_audit_entries(route_db_session))

    request_ids = _list_audit_entry_request_ids(
        client, auth_header(actors.compact_admin.email), entity_id=actors.ks_state_staff.id
    )

    assert request_ids == ['req-b']


def test_filtering_by_time_includes_the_entry_at_occurred_from_and_not_the_one_at_occurred_to(
    client, auth_header, route_db_session
):
    actors = run_on_app_event_loop(client, lambda: _insert_audit_entries(route_db_session))

    # req-b occurred at 01:00 and req-c at 02:00.
    request_ids = _list_audit_entry_request_ids(
        client,
        auth_header(actors.compact_admin.email),
        occurred_from='2026-10-01T01:00:00Z',
        occurred_to='2026-10-01T02:00:00Z',
    )

    assert request_ids == ['req-b']


def test_sorting_by_occurred_at_with_a_page_size_of_two_returns_the_two_oldest_entries(
    client, auth_header, route_db_session
):
    actors = run_on_app_event_loop(client, lambda: _insert_audit_entries(route_db_session))

    request_ids = _list_audit_entry_request_ids(
        client, auth_header(actors.compact_admin.email), sort='occurred_at', page_size=2
    )

    assert request_ids == ['req-a', 'req-b']


def test_filtering_by_an_actor_email_that_belongs_to_no_user_returns_nothing(
    client, auth_header, route_db_session
):
    actors = run_on_app_event_loop(client, lambda: _insert_audit_entries(route_db_session))

    request_ids = _list_audit_entry_request_ids(
        client, auth_header(actors.compact_admin.email), actor_email='nobody@example.com'
    )

    assert request_ids == []


def test_reading_the_audit_log_as_state_staff_returns_403(client, auth_header, route_db_session):
    actors = run_on_app_event_loop(client, lambda: _insert_audit_entries(route_db_session))

    response = client.get(_AUDIT_LOG_ENDPOINT, headers=auth_header(actors.ks_state_staff.email))

    assert (response.status_code, response.json()) == (
        403,
        {'code': 'FORBIDDEN', 'details': ['You need the compact_admin permission']},
    )
