"""Staff accounts through the API: who may create and change them, and what each change records."""

import uuid
from dataclasses import dataclass

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.repo.audit_log import AuditLogEntry
from licensing_api.repo.domain_event import DomainEvent
from licensing_api.repo.user import User
from tests.factories import make_user


def _email(label: str = 'staff') -> str:
    return f'{label}.{uuid.uuid4().hex[:12]}@example.com'


def _new(email: str, role: str = 'state_staff', **fields) -> dict:
    return {'email': email, 'given_name': 'Jo', 'family_name': 'Smith', 'role': role, **fields}


@dataclass
class Recorded:
    """What the API wrote about one user: its row, its audit entries, and its events."""

    user: User
    audit: list[AuditLogEntry]
    events: list[str]


@pytest.fixture
def add_user(client, route_db_session):
    """Adds a user to the route session and returns their email."""

    def _add(role: str, state_code: str | None = None, **fields) -> str:
        email = fields.pop('email', None) or _email(role)
        client.portal.call(
            lambda: make_user(
                route_db_session, email=email, role=role, state_code=state_code, **fields
            )
        )
        return email

    return _add


@pytest.fixture
def recorded(client, route_db_session):
    """Reads back what the API wrote about the user with an email."""

    async def _read(session: AsyncSession, email: str) -> Recorded:
        user = (await session.scalars(select(User).where(col(User.email) == email))).one()
        await session.refresh(user)
        audit = (
            await session.scalars(
                select(AuditLogEntry)
                .where(
                    col(AuditLogEntry.entity_type) == 'users',
                    col(AuditLogEntry.entity_id) == user.id,
                )
                .order_by(col(AuditLogEntry.id))
            )
        ).all()
        events = (
            await session.scalars(
                select(col(DomainEvent.type))
                .where(
                    col(DomainEvent.aggregate_type) == 'users',
                    col(DomainEvent.aggregate_id) == user.id,
                )
                .order_by(col(DomainEvent.id))
            )
        ).all()
        return Recorded(user=user, audit=list(audit), events=list(events))

    return lambda email: client.portal.call(_read, route_db_session, email)


@pytest.fixture
def kansas_admin(add_user, recorded) -> tuple[str, int]:
    """A Kansas state administrator: their email and user ID."""
    email = add_user('state_admin', 'KS', permissions={'KS': ['admin']})
    return email, recorded(email).user.id


def test_a_state_administrator_manages_their_own_states_staff(
    client, auth_header, recorded, kansas_admin
):
    admin_email, admin_id = kansas_admin
    headers = auth_header(admin_email)
    email = _email()
    base = '/api/states/KS/staff'

    created = client.post(
        base, headers=headers, json=_new(email.upper(), grants=['write', 'read_private', 'write'])
    )
    permitted = client.put(
        f'{base}/permissions', headers=headers, json={'email': email, 'grants': ['read_private']}
    )
    resent = client.post(f'{base}/resend-invite', headers=headers, json={'email': email})
    reset = client.post(f'{base}/reset-mfa', headers=headers, json={'email': email})
    deactivated = client.post(f'{base}/deactivate', headers=headers, json={'email': email})

    assert created.status_code == 201
    assert created.json()['data'] == {
        'email': email,
        'given_name': 'Jo',
        'family_name': 'Smith',
        'role': 'state_staff',
        'state_code': 'KS',
        'is_active': True,
        'grants': ['read_private', 'write'],
    }
    assert permitted.json()['data']['grants'] == ['read_private']
    assert (resent.status_code, reset.status_code) == (200, 200)
    assert deactivated.json()['data']['is_active'] is False
    staff = recorded(email)
    assert [(e.action, e.actor_user_id) for e in staff.audit] == [
        ('user.created', admin_id),
        ('user.permissions_changed', admin_id),
        ('user.invite_resent', admin_id),
        ('user.mfa_reset', admin_id),
        ('user.deactivated', admin_id),
    ]
    assert staff.audit[0].after == {
        'role': 'state_staff',
        'state_code': 'KS',
        'permissions': {'KS': ['read_private', 'write']},
    }
    assert (staff.audit[1].before, staff.audit[1].after) == (
        {'KS': ['read_private', 'write']},
        {'KS': ['read_private']},
    )
    assert staff.events == ['user.invited', 'user.invited', 'user.mfa_reset']
    assert (staff.user.public_id, staff.user.updated_by) == (None, admin_id)


def test_a_state_administrator_cannot_reach_another_states_staff(
    client, auth_header, add_user, kansas_admin
):
    headers = auth_header(kansas_admin[0])
    missouri = add_user('state_staff', 'MO')

    other_state = client.post('/api/states/MO/staff', headers=headers, json=_new(_email()))
    other_states_user = client.post(
        '/api/states/KS/staff/deactivate', headers=headers, json={'email': missouri}
    )

    assert other_state.status_code == 403
    assert other_states_user.status_code == 404
    assert other_states_user.json()['code'] == 'NOT_FOUND'


def test_a_licensee_or_commission_user_is_not_a_states_staff_member(
    client, auth_header, add_user, kansas_admin
):
    headers = auth_header(kansas_admin[0])

    for email in (add_user('licensee', 'KS'), add_user('compact_admin')):
        response = client.post(
            '/api/states/KS/staff/reset-mfa', headers=headers, json={'email': email}
        )
        assert response.status_code == 404


def test_state_staff_without_the_admin_grant_are_refused(client, auth_header, add_user):
    staff = add_user('state_staff', 'KS', permissions={'KS': ['write']})

    response = client.post('/api/states/KS/staff', headers=auth_header(staff), json=_new(_email()))

    assert response.status_code == 403
    assert response.json()['code'] == 'FORBIDDEN'


def test_the_commission_manages_any_states_staff(client, auth_header, add_user, recorded):
    commission = add_user('compact_admin')
    headers = auth_header(commission)
    email = _email()
    base = '/api/commission/states/mo/staff'

    created = client.post(base, headers=headers, json=_new(email, 'state_admin', grants=['admin']))
    client.put(f'{base}/permissions', headers=headers, json={'email': email, 'grants': []})
    client.post(f'{base}/resend-invite', headers=headers, json={'email': email})
    client.post(f'{base}/reset-mfa', headers=headers, json={'email': email})
    client.post(f'{base}/deactivate', headers=headers, json={'email': email})

    assert created.status_code == 201
    assert created.json()['data']['state_code'] == 'MO'
    staff = recorded(email)
    assert [e.action for e in staff.audit] == [
        'user.created',
        'user.permissions_changed',
        'user.invite_resent',
        'user.mfa_reset',
        'user.deactivated',
    ]
    assert staff.user.permissions == {'MO': []}
    assert staff.events == ['user.invited', 'user.invited', 'user.mfa_reset']


def test_the_commission_cannot_use_a_states_own_routes_or_an_unknown_state(
    client, auth_header, add_user
):
    headers = auth_header(add_user('compact_admin'))

    states_route = client.post('/api/states/KS/staff', headers=headers, json=_new(_email()))
    unknown_state = client.post(
        '/api/commission/states/ZZ/staff', headers=headers, json=_new(_email())
    )

    assert states_route.status_code == 403
    assert unknown_state.status_code == 404


def test_the_commission_resets_any_staff_members_authenticator(
    client, auth_header, add_user, recorded
):
    headers = auth_header(add_user('compact_admin'))
    state_staff = add_user('state_staff', 'KS', permissions={'KS': ['write']})
    commission_staff = add_user('compact_admin', permissions={'*': ['read_ssn']})
    url = '/api/commission/users/reset-mfa'

    for_state = client.post(url, headers=headers, json={'email': state_staff})
    for_commission = client.post(url, headers=headers, json={'email': commission_staff})
    for_operator = client.post(url, headers=headers, json={'email': add_user('admin')})

    assert for_state.json()['data']['grants'] == ['write']
    assert for_commission.json()['data']['grants'] == ['read_ssn']
    assert for_operator.status_code == 404
    assert recorded(state_staff).events == ['user.mfa_reset']


def test_the_commission_resets_a_pas_authenticator(client, auth_header, add_user, recorded):
    headers = auth_header(add_user('compact_admin'))
    pa = add_user('licensee', given_name=None, family_name=None)

    response = client.post('/api/commission/users/reset-mfa', headers=headers, json={'email': pa})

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
    pa_record = recorded(pa)
    assert [entry.action for entry in pa_record.audit] == ['user.mfa_reset']
    assert pa_record.events == ['user.mfa_reset']


def test_a_states_admin_cannot_reset_a_pas_authenticator(
    client, auth_header, add_user, kansas_admin, recorded
):
    pa = add_user('licensee')

    response = client.post(
        '/api/commission/users/reset-mfa',
        headers=auth_header(kansas_admin[0]),
        json={'email': pa},
    )

    assert response.status_code == 403
    assert (recorded(pa).audit, recorded(pa).events) == ([], [])


def test_only_the_system_operator_manages_commission_accounts(
    client, auth_header, add_user, recorded
):
    operator = auth_header(add_user('admin'))
    email = _email('commission')
    new = {'email': email, 'given_name': 'Sam', 'family_name': 'Lee', 'grants': ['read_ssn']}

    refused = client.post(
        '/api/admin/staff', headers=auth_header(add_user('compact_admin')), json=new
    )
    created = client.post('/api/admin/staff', headers=operator, json=new)
    permitted = client.put(
        '/api/admin/staff/permissions', headers=operator, json={'email': email, 'grants': []}
    )
    resent = client.post('/api/admin/staff/resend-invite', headers=operator, json={'email': email})
    deactivated = client.post(
        '/api/admin/staff/deactivate', headers=operator, json={'email': email}
    )

    assert refused.status_code == 403
    assert created.status_code == 201
    commission_account = created.json()['data']
    assert (commission_account['role'], commission_account['state_code']) == ('compact_admin', None)
    assert commission_account['grants'] == ['read_ssn']
    assert permitted.json()['data']['grants'] == []
    assert resent.status_code == 200
    assert deactivated.json()['data']['is_active'] is False
    assert recorded(email).events == ['user.invited', 'user.invited']


def test_a_commission_account_may_be_granted_only_read_ssn(client, auth_header, add_user):
    operator = auth_header(add_user('admin'))
    new = {'email': _email(), 'given_name': 'Sam', 'family_name': 'Lee', 'grants': ['write']}

    response = client.post('/api/admin/staff', headers=operator, json=new)

    assert response.status_code == 422
    assert response.json()['details'] == ['body.grants: a compact_admin cannot be granted write']


def test_a_taken_email_is_refused_whatever_its_capitals(
    client, auth_header, add_user, kansas_admin
):
    taken = add_user('licensee', email=_email('Taken'))

    response = client.post(
        '/api/states/KS/staff', headers=auth_header(kansas_admin[0]), json=_new(taken.lower())
    )

    assert response.status_code == 409
    assert response.json() == {
        'code': 'USER_EXISTS',
        'details': ['An account with this email already exists'],
    }


@pytest.mark.parametrize(
    'body',
    [
        _new('jo@example.com', 'licensee'),
        _new('jo@example.com', 'compact_admin'),
        _new('jo@example.com', grants=['compact_admin']),
        _new('jo@example.com', grants=['delete_everything']),
        _new('not-an-email'),
        _new('jo@example.com', given_name=' '),
        _new('jo@example.com', state_code='MO'),
    ],
    ids=[
        'licensee role',
        'commission role',
        'role permission as grant',
        'unknown grant',
        'bad email',
        'blank name',
        'unknown field',
    ],
)
def test_a_new_state_staff_member_must_be_valid(client, auth_header, kansas_admin, body):
    response = client.post('/api/states/KS/staff', headers=auth_header(kansas_admin[0]), json=body)

    assert response.status_code == 422
    assert response.json()['code'] == 'VALIDATION_ERROR'


def test_new_grants_apply_from_the_users_next_request(client, auth_header, add_user, kansas_admin):
    staff = add_user('state_staff', 'KS')
    staff_headers = auth_header(staff)
    before = client.post('/api/states/KS/staff', headers=staff_headers, json=_new(_email()))

    client.put(
        '/api/states/KS/staff/permissions',
        headers=auth_header(kansas_admin[0]),
        json={'email': staff, 'grants': ['admin']},
    )
    after = client.post('/api/states/KS/staff', headers=staff_headers, json=_new(_email()))

    assert (before.status_code, after.status_code) == (403, 201)


def test_a_deactivated_users_next_request_is_refused(client, auth_header, add_user, kansas_admin):
    staff = add_user('state_staff', 'KS')
    assert client.get('/api/me', headers=auth_header(staff)).status_code == 200

    client.post(
        '/api/states/KS/staff/deactivate',
        headers=auth_header(kansas_admin[0]),
        json={'email': staff},
    )
    response = client.get('/api/me', headers=auth_header(staff))

    assert response.status_code == 403
    assert response.json()['code'] == 'USER_INACTIVE'


def test_repeating_a_change_records_nothing_more(
    client, auth_header, add_user, recorded, kansas_admin
):
    headers = auth_header(kansas_admin[0])
    staff = add_user('state_staff', 'KS', permissions={'KS': ['write']})
    deactivated = add_user('state_staff', 'KS', is_active=False)

    same_grants = client.put(
        '/api/states/KS/staff/permissions',
        headers=headers,
        json={'email': staff, 'grants': ['write']},
    )
    again = client.post(
        '/api/states/KS/staff/deactivate', headers=headers, json={'email': deactivated}
    )

    assert (same_grants.status_code, again.status_code) == (200, 200)
    assert again.json()['data']['is_active'] is False
    assert recorded(staff).audit == []
    assert recorded(deactivated).audit == []


def test_a_deactivated_users_invitation_is_not_sent_again(
    client, auth_header, add_user, recorded, kansas_admin
):
    deactivated = add_user('state_staff', 'KS', is_active=False)

    response = client.post(
        '/api/states/KS/staff/resend-invite',
        headers=auth_header(kansas_admin[0]),
        json={'email': deactivated},
    )

    assert response.status_code == 409
    assert response.json() == {'code': 'USER_INACTIVE', 'details': ['The account is deactivated']}
    assert recorded(deactivated).audit == []
    assert recorded(deactivated).events == []
