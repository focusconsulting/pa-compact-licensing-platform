"""Staff accounts through the API: who may create and change them, and what each change records."""

from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.permissions import COMMISSION_GRANTS_KEY
from licensing_api.repo.audit_log import AuditLogEntry
from licensing_api.repo.domain_event import DomainEvent
from licensing_api.repo.user import User
from tests.factories import generate_unique_email, make_user
from tests.route_helpers import run_on_app_event_loop

_KS_STAFF_ENDPOINT = '/api/states/KS/staff'
_COMMISSION_KS_STAFF_ENDPOINT = '/api/commission/states/KS/staff'
_COMMISSION_STAFF_ENDPOINT = '/api/admin/staff'
_RESET_ANY_USERS_MFA_ENDPOINT = '/api/commission/users/reset-mfa'

_NO_SUCH_STAFF_MEMBER_RESPONSE_BODY = {'code': 'NOT_FOUND', 'details': ['No such staff member']}
_NEEDS_THE_ADMIN_GRANT_RESPONSE_BODY = {
    'code': 'FORBIDDEN',
    'details': ['You need the admin permission'],
}


def _new_staff_request_body(email: str, role: str = 'state_staff', **fields: object) -> dict:
    """Return the body that creates a state's staff member named Jo Smith; ``fields`` replace or add to it."""
    return {'email': email, 'given_name': 'Jo', 'family_name': 'Smith', 'role': role, **fields}


def _staff_response_body(email: str, **fields: object) -> dict:
    """Return the response for an active Kansas ``state_staff`` account named Test User with no grants, which is what ``insert_user_and_return_email`` makes; ``fields`` replace those values."""
    account = {
        'email': email,
        'given_name': 'Test',
        'family_name': 'User',
        'role': 'state_staff',
        'state_code': 'KS',
        'is_active': True,
        'grants': [],
    }
    return {'data': account | fields}


@dataclass
class UserWithAuditEntriesAndEvents:
    """What the API wrote about one user: its row, its audit entries, and the types of its events, each oldest first."""

    user: User
    audit_entries: list[AuditLogEntry]
    event_types: list[str]

    def audit_actions_actors_and_changes(self) -> list[tuple[str, int | None, Any, Any]]:
        """Return each audit entry's action, the ID of the user who made it, and the values before and after."""
        return [
            (entry.action, entry.actor_user_id, entry.before, entry.after)
            for entry in self.audit_entries
        ]


InsertUserAndReturnEmail = Callable[..., str]
FetchUserWithAuditEntriesAndEvents = Callable[[str], UserWithAuditEntriesAndEvents]


@pytest.fixture
def insert_user_and_return_email(
    client: TestClient, route_db_session: AsyncSession
) -> InsertUserAndReturnEmail:
    """Return a function that inserts a user where the routes see them and returns their email.

    It takes the role, the state code (None for a user with no state), and any other ``User``
    fields.
    """

    def _insert_user_and_return_email(
        role: str, state_code: str | None = None, **fields: Any
    ) -> str:
        email = fields.pop('email', None) or generate_unique_email(role)
        run_on_app_event_loop(
            client,
            partial(
                make_user,
                route_db_session,
                email=email,
                role=role,
                state_code=state_code,
                **fields,
            ),
        )
        return email

    return _insert_user_and_return_email


async def _fetch_user_with_audit_entries_and_events(
    session: AsyncSession, email: str
) -> UserWithAuditEntriesAndEvents:
    user = (await session.scalars(select(User).where(col(User.email) == email))).one()
    await session.refresh(user)
    audit_entries = await session.scalars(
        select(AuditLogEntry)
        .where(col(AuditLogEntry.entity_type) == 'users', col(AuditLogEntry.entity_id) == user.id)
        .order_by(col(AuditLogEntry.id))
    )
    event_types = await session.scalars(
        select(col(DomainEvent.type))
        .where(col(DomainEvent.aggregate_type) == 'users', col(DomainEvent.aggregate_id) == user.id)
        .order_by(col(DomainEvent.id))
    )
    return UserWithAuditEntriesAndEvents(
        user=user, audit_entries=list(audit_entries.all()), event_types=list(event_types.all())
    )


@pytest.fixture
def fetch_user_with_audit_entries_and_events(
    client: TestClient, route_db_session: AsyncSession
) -> FetchUserWithAuditEntriesAndEvents:
    """Return a function that reads back what the API wrote about the user with an email."""
    return lambda email: run_on_app_event_loop(
        client, partial(_fetch_user_with_audit_entries_and_events, route_db_session, email)
    )


@pytest.fixture
def ks_state_admin_email(insert_user_and_return_email: InsertUserAndReturnEmail) -> str:
    """The email of a Kansas state administrator, who holds the ``admin`` grant in Kansas."""
    return insert_user_and_return_email('state_admin', 'KS', permissions={'KS': ['admin']})


@pytest.fixture
def ks_state_admin_user_id(
    ks_state_admin_email: str,
    fetch_user_with_audit_entries_and_events: FetchUserWithAuditEntriesAndEvents,
) -> int:
    return fetch_user_with_audit_entries_and_events(ks_state_admin_email).user.id


@dataclass
class KsStaffManager:
    """A caller who may manage Kansas staff, and the routes they do it through."""

    auth_headers: dict
    ks_staff_endpoint: str
    user_id: int


@pytest.fixture(params=['ks_state_admin', 'compact_admin'])
def ks_staff_manager(
    request, auth_header, insert_user_and_return_email, fetch_user_with_audit_entries_and_events
) -> KsStaffManager:
    """Each kind of caller who may manage Kansas staff: a Kansas state administrator on the state's own routes, and a Commission administrator on the Commission's routes."""
    if request.param == 'ks_state_admin':
        email = insert_user_and_return_email('state_admin', 'KS', permissions={'KS': ['admin']})
        endpoint = _KS_STAFF_ENDPOINT
    else:
        email = insert_user_and_return_email('compact_admin')
        endpoint = _COMMISSION_KS_STAFF_ENDPOINT
    user_id = fetch_user_with_audit_entries_and_events(email).user.id
    return KsStaffManager(auth_header(email), endpoint, user_id)


def test_creating_a_states_staff_member_returns_201_with_the_account_and_sends_an_invitation(
    client, ks_staff_manager, fetch_user_with_audit_entries_and_events
):
    email = generate_unique_email('staff')

    response = client.post(
        ks_staff_manager.ks_staff_endpoint,
        headers=ks_staff_manager.auth_headers,
        json={
            'email': email,
            'given_name': 'Jo',
            'family_name': 'Smith',
            'role': 'state_staff',
            'grants': ['write', 'read_private'],
        },
    )

    assert (response.status_code, response.json()) == (
        201,
        {
            'data': {
                'email': email,
                'given_name': 'Jo',
                'family_name': 'Smith',
                'role': 'state_staff',
                'state_code': 'KS',
                'is_active': True,
                'grants': ['read_private', 'write'],
            }
        },
    )
    created = fetch_user_with_audit_entries_and_events(email)
    assert created.audit_actions_actors_and_changes() == [
        (
            'user.created',
            ks_staff_manager.user_id,
            None,
            {
                'role': 'state_staff',
                'state_code': 'KS',
                'permissions': {'KS': ['read_private', 'write']},
            },
        )
    ]
    # The Worker sends the invitation email when it handles this event.
    assert created.event_types == ['user.invited']
    # public_id is the ID Cognito gives the account, which is saved at the person's first sign-in.
    assert (created.user.public_id, created.user.created_by) == (None, ks_staff_manager.user_id)


def test_creating_staff_with_capitals_in_the_email_returns_the_email_in_lower_case(
    client, auth_header, ks_state_admin_email
):
    email = generate_unique_email('staff')

    response = client.post(
        _KS_STAFF_ENDPOINT,
        headers=auth_header(ks_state_admin_email),
        json=_new_staff_request_body(email.upper()),
    )

    assert (response.status_code, response.json()) == (
        201,
        _staff_response_body(email, given_name='Jo', family_name='Smith'),
    )


def test_creating_staff_with_a_grant_listed_twice_returns_the_grant_once(
    client, auth_header, ks_state_admin_email
):
    email = generate_unique_email('staff')

    response = client.post(
        _KS_STAFF_ENDPOINT,
        headers=auth_header(ks_state_admin_email),
        json=_new_staff_request_body(email, grants=['write', 'write']),
    )

    assert (response.status_code, response.json()) == (
        201,
        _staff_response_body(email, given_name='Jo', family_name='Smith', grants=['write']),
    )


def test_a_compact_admin_creating_a_state_admin_with_a_lower_case_state_in_the_path_returns_201(
    client, auth_header, insert_user_and_return_email
):
    email = generate_unique_email('staff')

    response = client.post(
        '/api/commission/states/mo/staff',
        headers=auth_header(insert_user_and_return_email('compact_admin')),
        json=_new_staff_request_body(email, 'state_admin', grants=['admin']),
    )

    assert (response.status_code, response.json()) == (
        201,
        _staff_response_body(
            email,
            given_name='Jo',
            family_name='Smith',
            role='state_admin',
            state_code='MO',
            grants=['admin'],
        ),
    )


def test_replacing_a_staff_members_grants_returns_the_new_grants_and_audits_the_old_and_new(
    client, ks_staff_manager, insert_user_and_return_email, fetch_user_with_audit_entries_and_events
):
    ks_state_staff = insert_user_and_return_email(
        'state_staff', 'KS', permissions={'KS': ['read_private', 'write']}
    )

    response = client.put(
        f'{ks_staff_manager.ks_staff_endpoint}/permissions',
        headers=ks_staff_manager.auth_headers,
        json={'email': ks_state_staff, 'grants': ['read_private']},
    )

    assert (response.status_code, response.json()) == (
        200,
        _staff_response_body(ks_state_staff, grants=['read_private']),
    )
    changed = fetch_user_with_audit_entries_and_events(ks_state_staff)
    assert changed.audit_actions_actors_and_changes() == [
        (
            'user.permissions_changed',
            ks_staff_manager.user_id,
            {'KS': ['read_private', 'write']},
            {'KS': ['read_private']},
        )
    ]
    assert changed.event_types == []
    assert changed.user.permissions == {'KS': ['read_private']}


def test_replacing_a_staff_members_grants_with_an_empty_list_leaves_them_none(
    client, ks_staff_manager, insert_user_and_return_email, fetch_user_with_audit_entries_and_events
):
    ks_state_staff = insert_user_and_return_email(
        'state_staff', 'KS', permissions={'KS': ['write']}
    )

    response = client.put(
        f'{ks_staff_manager.ks_staff_endpoint}/permissions',
        headers=ks_staff_manager.auth_headers,
        json={'email': ks_state_staff, 'grants': []},
    )

    assert (response.status_code, response.json()) == (200, _staff_response_body(ks_state_staff))
    assert fetch_user_with_audit_entries_and_events(ks_state_staff).user.permissions == {'KS': []}


def test_resending_a_staff_members_invitation_returns_200_and_emits_the_invitation_event(
    client, ks_staff_manager, insert_user_and_return_email, fetch_user_with_audit_entries_and_events
):
    ks_state_staff = insert_user_and_return_email('state_staff', 'KS')

    response = client.post(
        f'{ks_staff_manager.ks_staff_endpoint}/resend-invite',
        headers=ks_staff_manager.auth_headers,
        json={'email': ks_state_staff},
    )

    assert (response.status_code, response.json()) == (200, _staff_response_body(ks_state_staff))
    invited_again = fetch_user_with_audit_entries_and_events(ks_state_staff)
    assert invited_again.audit_actions_actors_and_changes() == [
        ('user.invite_resent', ks_staff_manager.user_id, None, None)
    ]
    assert invited_again.event_types == ['user.invited']


def test_resetting_a_staff_members_authenticator_returns_200_and_emits_the_reset_event(
    client, ks_staff_manager, insert_user_and_return_email, fetch_user_with_audit_entries_and_events
):
    ks_state_staff = insert_user_and_return_email('state_staff', 'KS')

    response = client.post(
        f'{ks_staff_manager.ks_staff_endpoint}/reset-mfa',
        headers=ks_staff_manager.auth_headers,
        json={'email': ks_state_staff},
    )

    assert (response.status_code, response.json()) == (200, _staff_response_body(ks_state_staff))
    reset = fetch_user_with_audit_entries_and_events(ks_state_staff)
    assert reset.audit_actions_actors_and_changes() == [
        ('user.mfa_reset', ks_staff_manager.user_id, None, None)
    ]
    # The Worker removes the authenticator app in Cognito when it handles this event.
    assert reset.event_types == ['user.mfa_reset']


def test_deactivating_a_staff_member_returns_them_inactive_and_audits_the_change(
    client, ks_staff_manager, insert_user_and_return_email, fetch_user_with_audit_entries_and_events
):
    ks_state_staff = insert_user_and_return_email('state_staff', 'KS')

    response = client.post(
        f'{ks_staff_manager.ks_staff_endpoint}/deactivate',
        headers=ks_staff_manager.auth_headers,
        json={'email': ks_state_staff},
    )

    assert (response.status_code, response.json()) == (
        200,
        _staff_response_body(ks_state_staff, is_active=False),
    )
    deactivated = fetch_user_with_audit_entries_and_events(ks_state_staff)
    assert deactivated.audit_actions_actors_and_changes() == [
        ('user.deactivated', ks_staff_manager.user_id, {'is_active': True}, {'is_active': False})
    ]
    assert deactivated.event_types == []
    assert deactivated.user.updated_by == ks_staff_manager.user_id


def test_a_state_admin_creating_staff_in_another_state_returns_403(
    client, auth_header, ks_state_admin_email
):
    response = client.post(
        '/api/states/MO/staff',
        headers=auth_header(ks_state_admin_email),
        json=_new_staff_request_body(generate_unique_email('staff')),
    )

    assert (response.status_code, response.json()) == (
        403,
        {'code': 'FORBIDDEN', 'details': ['You have no access to MO']},
    )


def test_a_state_admin_deactivating_another_states_staff_on_their_own_states_route_returns_404(
    client,
    auth_header,
    insert_user_and_return_email,
    ks_state_admin_email,
    fetch_user_with_audit_entries_and_events,
):
    mo_state_staff = insert_user_and_return_email('state_staff', 'MO')

    response = client.post(
        f'{_KS_STAFF_ENDPOINT}/deactivate',
        headers=auth_header(ks_state_admin_email),
        json={'email': mo_state_staff},
    )

    assert (response.status_code, response.json()) == (404, _NO_SUCH_STAFF_MEMBER_RESPONSE_BODY)
    assert fetch_user_with_audit_entries_and_events(mo_state_staff).user.is_active is True


@pytest.mark.parametrize(
    ('role', 'state_code'),
    [
        pytest.param('licensee', 'KS', id='pa'),
        pytest.param('compact_admin', None, id='compact_admin'),
    ],
)
def test_resetting_the_authenticator_of_a_user_who_is_not_state_staff_on_a_state_route_returns_404(
    client, auth_header, insert_user_and_return_email, ks_state_admin_email, role, state_code
):
    not_state_staff = insert_user_and_return_email(role, state_code)

    response = client.post(
        f'{_KS_STAFF_ENDPOINT}/reset-mfa',
        headers=auth_header(ks_state_admin_email),
        json={'email': not_state_staff},
    )

    assert (response.status_code, response.json()) == (404, _NO_SUCH_STAFF_MEMBER_RESPONSE_BODY)


def test_state_staff_without_the_admin_grant_creating_staff_returns_403(
    client, auth_header, insert_user_and_return_email
):
    ks_state_staff = insert_user_and_return_email(
        'state_staff', 'KS', permissions={'KS': ['write']}
    )

    response = client.post(
        _KS_STAFF_ENDPOINT,
        headers=auth_header(ks_state_staff),
        json=_new_staff_request_body(generate_unique_email('staff')),
    )

    assert (response.status_code, response.json()) == (403, _NEEDS_THE_ADMIN_GRANT_RESPONSE_BODY)


def test_a_compact_admin_creating_staff_on_a_states_own_route_returns_403(
    client, auth_header, insert_user_and_return_email
):
    response = client.post(
        _KS_STAFF_ENDPOINT,
        headers=auth_header(insert_user_and_return_email('compact_admin')),
        json=_new_staff_request_body(generate_unique_email('staff')),
    )

    assert (response.status_code, response.json()) == (
        403,
        {'code': 'FORBIDDEN', 'details': ['You have no access to KS']},
    )


def test_a_compact_admin_creating_staff_in_a_state_code_that_does_not_exist_returns_404(
    client, auth_header, insert_user_and_return_email
):
    response = client.post(
        '/api/commission/states/ZZ/staff',
        headers=auth_header(insert_user_and_return_email('compact_admin')),
        json=_new_staff_request_body(generate_unique_email('staff')),
    )

    assert (response.status_code, response.json()) == (
        404,
        {'code': 'NOT_FOUND', 'details': ['No such state']},
    )


def test_a_compact_admin_resetting_state_staffs_authenticator_by_email_alone_returns_their_state_grants(
    client, auth_header, insert_user_and_return_email, fetch_user_with_audit_entries_and_events
):
    ks_state_staff = insert_user_and_return_email(
        'state_staff', 'KS', permissions={'KS': ['write']}
    )

    response = client.post(
        _RESET_ANY_USERS_MFA_ENDPOINT,
        headers=auth_header(insert_user_and_return_email('compact_admin')),
        json={'email': ks_state_staff},
    )

    assert (response.status_code, response.json()) == (
        200,
        _staff_response_body(ks_state_staff, grants=['write']),
    )
    assert fetch_user_with_audit_entries_and_events(ks_state_staff).event_types == [
        'user.mfa_reset'
    ]


def test_a_compact_admin_resetting_another_compact_admins_authenticator_returns_their_commission_grants(
    client, auth_header, insert_user_and_return_email
):
    # A Commission user works for no state, so their grants are stored under COMMISSION_GRANTS_KEY.
    other_compact_admin = insert_user_and_return_email(
        'compact_admin', permissions={COMMISSION_GRANTS_KEY: ['read_ssn']}
    )

    response = client.post(
        _RESET_ANY_USERS_MFA_ENDPOINT,
        headers=auth_header(insert_user_and_return_email('compact_admin')),
        json={'email': other_compact_admin},
    )

    assert (response.status_code, response.json()) == (
        200,
        _staff_response_body(
            other_compact_admin, role='compact_admin', state_code=None, grants=['read_ssn']
        ),
    )


def test_a_compact_admin_resetting_a_system_admins_authenticator_returns_404(
    client, auth_header, insert_user_and_return_email, fetch_user_with_audit_entries_and_events
):
    system_admin = insert_user_and_return_email('admin')

    response = client.post(
        _RESET_ANY_USERS_MFA_ENDPOINT,
        headers=auth_header(insert_user_and_return_email('compact_admin')),
        json={'email': system_admin},
    )

    assert (response.status_code, response.json()) == (404, _NO_SUCH_STAFF_MEMBER_RESPONSE_BODY)
    assert fetch_user_with_audit_entries_and_events(system_admin).event_types == []


def test_a_compact_admin_resetting_a_pas_authenticator_returns_the_account_and_emits_the_reset_event(
    client, auth_header, insert_user_and_return_email, fetch_user_with_audit_entries_and_events
):
    compact_admin = insert_user_and_return_email('compact_admin')
    pa = insert_user_and_return_email('licensee', given_name=None, family_name=None)

    response = client.post(
        _RESET_ANY_USERS_MFA_ENDPOINT, headers=auth_header(compact_admin), json={'email': pa}
    )

    assert (response.status_code, response.json()) == (
        200,
        {
            'data': {
                'email': pa,
                'given_name': None,
                'family_name': None,
                'role': 'licensee',
                'state_code': None,
                'is_active': True,
                'grants': [],
            }
        },
    )
    pa_record = fetch_user_with_audit_entries_and_events(pa)
    assert [entry.action for entry in pa_record.audit_entries] == ['user.mfa_reset']
    assert pa_record.event_types == ['user.mfa_reset']


def test_a_state_admin_resetting_a_pas_authenticator_returns_403_and_records_nothing(
    client,
    auth_header,
    insert_user_and_return_email,
    ks_state_admin_email,
    fetch_user_with_audit_entries_and_events,
):
    pa = insert_user_and_return_email('licensee')

    response = client.post(
        _RESET_ANY_USERS_MFA_ENDPOINT, headers=auth_header(ks_state_admin_email), json={'email': pa}
    )

    assert (response.status_code, response.json()) == (
        403,
        {'code': 'FORBIDDEN', 'details': ['You need the compact_admin permission']},
    )
    pa_record = fetch_user_with_audit_entries_and_events(pa)
    assert (pa_record.audit_entries, pa_record.event_types) == ([], [])


def _new_commission_staff_request_body(email: str, grants: list[str]) -> dict:
    return {'email': email, 'given_name': 'Sam', 'family_name': 'Lee', 'grants': grants}


def _commission_staff_response_body(email: str, **fields: object) -> dict:
    """Return the response for an active Commission staff account named Sam Lee with no grants; ``fields`` replace those values."""
    account = {
        'email': email,
        'given_name': 'Sam',
        'family_name': 'Lee',
        'role': 'compact_admin',
        'state_code': None,
        'is_active': True,
        'grants': [],
    }
    return {'data': account | fields}


@pytest.fixture
def system_admin_headers(auth_header, insert_user_and_return_email) -> dict:
    """The sign-in headers of a system administrator, the role the code calls ``admin``."""
    return auth_header(insert_user_and_return_email('admin'))


def _insert_commission_staff_named_sam_lee(
    insert_user_and_return_email: InsertUserAndReturnEmail, **fields: Any
) -> str:
    return insert_user_and_return_email(
        'compact_admin', given_name='Sam', family_name='Lee', **fields
    )


def test_a_compact_admin_creating_commission_staff_returns_403(
    client, auth_header, insert_user_and_return_email
):
    response = client.post(
        _COMMISSION_STAFF_ENDPOINT,
        headers=auth_header(insert_user_and_return_email('compact_admin')),
        json=_new_commission_staff_request_body(generate_unique_email('commission'), ['read_ssn']),
    )

    assert (response.status_code, response.json()) == (
        403,
        {'code': 'FORBIDDEN', 'details': ['You need the system_admin permission']},
    )


def test_a_system_admin_creating_commission_staff_returns_201_with_the_account_and_sends_an_invitation(
    client, system_admin_headers, fetch_user_with_audit_entries_and_events
):
    email = generate_unique_email('commission')

    response = client.post(
        _COMMISSION_STAFF_ENDPOINT,
        headers=system_admin_headers,
        json=_new_commission_staff_request_body(email, ['read_ssn']),
    )

    assert (response.status_code, response.json()) == (
        201,
        _commission_staff_response_body(email, grants=['read_ssn']),
    )
    assert fetch_user_with_audit_entries_and_events(email).event_types == ['user.invited']


def test_a_system_admin_replacing_commission_staffs_grants_with_an_empty_list_leaves_them_none(
    client, system_admin_headers, insert_user_and_return_email
):
    commission_staff = _insert_commission_staff_named_sam_lee(
        insert_user_and_return_email, permissions={COMMISSION_GRANTS_KEY: ['read_ssn']}
    )

    response = client.put(
        f'{_COMMISSION_STAFF_ENDPOINT}/permissions',
        headers=system_admin_headers,
        json={'email': commission_staff, 'grants': []},
    )

    assert (response.status_code, response.json()) == (
        200,
        _commission_staff_response_body(commission_staff),
    )


def test_a_system_admin_resending_commission_staffs_invitation_returns_200_and_emits_the_invitation_event(
    client,
    system_admin_headers,
    insert_user_and_return_email,
    fetch_user_with_audit_entries_and_events,
):
    commission_staff = _insert_commission_staff_named_sam_lee(insert_user_and_return_email)

    response = client.post(
        f'{_COMMISSION_STAFF_ENDPOINT}/resend-invite',
        headers=system_admin_headers,
        json={'email': commission_staff},
    )

    assert (response.status_code, response.json()) == (
        200,
        _commission_staff_response_body(commission_staff),
    )
    assert fetch_user_with_audit_entries_and_events(commission_staff).event_types == [
        'user.invited'
    ]


def test_a_system_admin_deactivating_commission_staff_returns_them_inactive(
    client, system_admin_headers, insert_user_and_return_email
):
    commission_staff = _insert_commission_staff_named_sam_lee(insert_user_and_return_email)

    response = client.post(
        f'{_COMMISSION_STAFF_ENDPOINT}/deactivate',
        headers=system_admin_headers,
        json={'email': commission_staff},
    )

    assert (response.status_code, response.json()) == (
        200,
        _commission_staff_response_body(commission_staff, is_active=False),
    )


def test_creating_commission_staff_with_the_write_grant_returns_422(client, system_admin_headers):
    """``read_ssn`` is the only grant Commission staff may hold; the test above creates one with it."""
    response = client.post(
        _COMMISSION_STAFF_ENDPOINT,
        headers=system_admin_headers,
        json=_new_commission_staff_request_body(generate_unique_email('staff'), ['write']),
    )

    assert (response.status_code, response.json()) == (
        422,
        {
            'code': 'VALIDATION_ERROR',
            'details': ['body.grants: a compact_admin cannot be granted write'],
        },
    )


def test_creating_staff_with_an_email_a_pa_holds_in_other_capitals_returns_409(
    client, auth_header, insert_user_and_return_email, ks_state_admin_email
):
    pa_email_with_a_capital = insert_user_and_return_email(
        'licensee', email=generate_unique_email('Taken')
    )

    response = client.post(
        _KS_STAFF_ENDPOINT,
        headers=auth_header(ks_state_admin_email),
        json=_new_staff_request_body(pa_email_with_a_capital.lower()),
    )

    assert (response.status_code, response.json()) == (
        409,
        {'code': 'USER_EXISTS', 'details': ['An account with this email already exists']},
    )


_ROLE_IS_NOT_A_STATE_ROLE = (
    "body.role: Input should be <Role.STATE_STAFF: 'state_staff'> or "
    "<Role.STATE_ADMIN: 'state_admin'>"
)


@pytest.mark.parametrize(
    ('request_body', 'expected_detail'),
    [
        pytest.param(
            _new_staff_request_body('jo@example.com', 'licensee'),
            _ROLE_IS_NOT_A_STATE_ROLE,
            id='licensee_role',
        ),
        pytest.param(
            _new_staff_request_body('jo@example.com', 'compact_admin'),
            _ROLE_IS_NOT_A_STATE_ROLE,
            id='compact_admin_role',
        ),
        pytest.param(
            _new_staff_request_body('jo@example.com', grants=['compact_admin']),
            'body.grants: a state_staff cannot be granted compact_admin',
            id='a_permission_that_only_a_role_gives_as_a_grant',
        ),
        pytest.param(
            _new_staff_request_body('jo@example.com', grants=['delete_everything']),
            "body.grants.0: Input should be 'manage_own_record', 'read_general', 'compact_admin', "
            "'system_admin', 'read_private', 'read_ssn', 'write' or 'admin'",
            id='a_grant_that_is_not_a_permission',
        ),
        pytest.param(
            _new_staff_request_body('not-an-email'),
            r"body.email: String should match pattern '^[^@\s]+@[^@\s]+\.[^@\s]+$'",
            id='email_that_is_not_an_address',
        ),
        pytest.param(
            _new_staff_request_body('jo@example.com', given_name=' '),
            'body.given_name: String should have at least 1 character',
            id='blank_given_name',
        ),
        pytest.param(
            _new_staff_request_body('jo@example.com', state_code='MO'),
            'body.state_code: Extra inputs are not permitted',
            id='a_field_the_body_does_not_have',
        ),
    ],
)
def test_creating_state_staff_with_an_invalid_body_returns_422(
    client, auth_header, ks_state_admin_email, request_body, expected_detail
):
    response = client.post(
        _KS_STAFF_ENDPOINT, headers=auth_header(ks_state_admin_email), json=request_body
    )

    assert (response.status_code, response.json()) == (
        422,
        {'code': 'VALIDATION_ERROR', 'details': [expected_detail]},
    )


def test_staff_given_the_admin_grant_through_the_route_can_create_staff_on_their_next_request(
    client, auth_header, insert_user_and_return_email, ks_state_admin_email
):
    """``test_permissions.py`` shows that grants are read on every request; this shows the route's change is one of those read."""
    ks_state_staff = insert_user_and_return_email('state_staff', 'KS')
    ks_state_staff_headers = auth_header(ks_state_staff)
    first_email, second_email = generate_unique_email('staff'), generate_unique_email('staff')
    before_the_grant = client.post(
        _KS_STAFF_ENDPOINT,
        headers=ks_state_staff_headers,
        json=_new_staff_request_body(first_email),
    )
    assert (before_the_grant.status_code, before_the_grant.json()) == (
        403,
        _NEEDS_THE_ADMIN_GRANT_RESPONSE_BODY,
    )

    client.put(
        f'{_KS_STAFF_ENDPOINT}/permissions',
        headers=auth_header(ks_state_admin_email),
        json={'email': ks_state_staff, 'grants': ['admin']},
    )
    after_the_grant = client.post(
        _KS_STAFF_ENDPOINT,
        headers=ks_state_staff_headers,
        json=_new_staff_request_body(second_email),
    )

    assert (after_the_grant.status_code, after_the_grant.json()) == (
        201,
        _staff_response_body(second_email, given_name='Jo', family_name='Smith'),
    )


def test_staff_deactivated_through_the_route_get_403_on_their_next_request(
    client, auth_header, insert_user_and_return_email, ks_state_admin_email
):
    """``test_permissions.py`` shows that an inactive user is refused; this shows the route's change is what refuses them."""
    ks_state_staff = insert_user_and_return_email('state_staff', 'KS')
    assert client.get('/api/me', headers=auth_header(ks_state_staff)).status_code == 200

    client.post(
        f'{_KS_STAFF_ENDPOINT}/deactivate',
        headers=auth_header(ks_state_admin_email),
        json={'email': ks_state_staff},
    )
    response = client.get('/api/me', headers=auth_header(ks_state_staff))

    assert (response.status_code, response.json()) == (
        403,
        {'code': 'USER_INACTIVE', 'details': ['User is inactive']},
    )


def test_replacing_grants_with_the_ones_already_held_returns_200_and_writes_no_audit_entry(
    client,
    auth_header,
    insert_user_and_return_email,
    fetch_user_with_audit_entries_and_events,
    ks_state_admin_email,
):
    ks_state_staff = insert_user_and_return_email(
        'state_staff', 'KS', permissions={'KS': ['write']}
    )

    response = client.put(
        f'{_KS_STAFF_ENDPOINT}/permissions',
        headers=auth_header(ks_state_admin_email),
        json={'email': ks_state_staff, 'grants': ['write']},
    )

    assert (response.status_code, response.json()) == (
        200,
        _staff_response_body(ks_state_staff, grants=['write']),
    )
    assert fetch_user_with_audit_entries_and_events(ks_state_staff).audit_entries == []


def test_deactivating_an_inactive_staff_member_returns_200_and_writes_no_audit_entry(
    client,
    auth_header,
    insert_user_and_return_email,
    fetch_user_with_audit_entries_and_events,
    ks_state_admin_email,
):
    inactive_ks_state_staff = insert_user_and_return_email('state_staff', 'KS', is_active=False)

    response = client.post(
        f'{_KS_STAFF_ENDPOINT}/deactivate',
        headers=auth_header(ks_state_admin_email),
        json={'email': inactive_ks_state_staff},
    )

    assert (response.status_code, response.json()) == (
        200,
        _staff_response_body(inactive_ks_state_staff, is_active=False),
    )
    assert fetch_user_with_audit_entries_and_events(inactive_ks_state_staff).audit_entries == []


def test_resending_the_invitation_of_an_inactive_staff_member_returns_409_and_records_nothing(
    client,
    auth_header,
    insert_user_and_return_email,
    fetch_user_with_audit_entries_and_events,
    ks_state_admin_email,
):
    inactive_ks_state_staff = insert_user_and_return_email('state_staff', 'KS', is_active=False)

    response = client.post(
        f'{_KS_STAFF_ENDPOINT}/resend-invite',
        headers=auth_header(ks_state_admin_email),
        json={'email': inactive_ks_state_staff},
    )

    assert (response.status_code, response.json()) == (
        409,
        {'code': 'USER_INACTIVE', 'details': ['The account is deactivated']},
    )
    not_invited = fetch_user_with_audit_entries_and_events(inactive_ks_state_staff)
    assert (not_invited.audit_entries, not_invited.event_types) == ([], [])
