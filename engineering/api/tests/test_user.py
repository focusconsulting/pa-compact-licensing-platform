import uuid
from functools import partial

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from licensing_api.__main__ import app
from licensing_api.errors import ErrorCode
from licensing_api.permissions import COMMISSION_GRANTS_KEY
from licensing_api.repo.user import get_user_by_email
from tests.factories import generate_unique_email, get_pool_for_role, make_user
from tests.route_helpers import run_on_app_event_loop


def test_me_returns_the_signed_in_users_profile_and_permissions(
    client, auth_header, route_db_session
):
    email = generate_unique_email()
    user_id = uuid.uuid4()
    run_on_app_event_loop(
        client,
        partial(
            make_user,
            route_db_session,
            email=email,
            public_id=user_id,
            given_name='Alex',
            family_name='Admin',
            role='admin',
        ),
    )

    response = client.get('/api/me', headers=auth_header(email, sub=str(user_id)))

    assert response.status_code == 200
    assert response.json() == {
        'data': {
            'user_id': str(user_id),
            'email': email,
            'given_name': 'Alex',
            'family_name': 'Admin',
            'role': 'admin',
            'state_code': None,
            'is_active': True,
            'permissions': ['read_general', 'compact_admin', 'system_admin', 'read_private'],
        }
    }


def test_me_with_an_email_that_has_no_user_returns_403(client, auth_header):
    response = client.get('/api/me', headers=auth_header(generate_unique_email()))

    assert response.status_code == 403
    assert response.json() == {'code': ErrorCode.UserNotFound, 'details': ['User not found']}


def test_a_token_from_a_sign_in_with_a_password_alone_returns_401_mfa_required(
    client, auth_header, route_db_session
):
    email = generate_unique_email()
    run_on_app_event_loop(client, partial(make_user, route_db_session, email=email))
    # The ``amr`` claim lists how the user signed in. ``pwd`` alone is a password with no code
    # from an authenticator app; the header the other tests send has ``pwd``, ``otp``, and ``mfa``.
    password_only_headers = auth_header(email, amr=['pwd'])

    response = client.get('/api/me', headers=password_only_headers)

    assert response.status_code == 401
    assert response.json() == {
        'code': ErrorCode.MfaRequired,
        'details': ['Sign-in did not use a second factor'],
    }


def test_first_sign_in_saves_the_tokens_sub_as_the_users_id(client, auth_header, route_db_session):
    """``sub`` is the claim holding the ID Cognito gives the account. A user created by an administrator has none until they first sign in."""
    email = generate_unique_email()
    run_on_app_event_loop(
        client,
        partial(
            make_user,
            route_db_session,
            email=email,
            public_id=None,
            given_name='Casey',
            family_name='Commission',
            role='compact_admin',
        ),
    )
    sub = uuid.uuid4()

    response = client.get('/api/me', headers=auth_header(email, sub=str(sub)))

    assert response.status_code == 200
    assert response.json() == {
        'data': {
            'user_id': str(sub),
            'email': email,
            'given_name': 'Casey',
            'family_name': 'Commission',
            'role': 'compact_admin',
            'state_code': None,
            'is_active': True,
            'permissions': ['read_general', 'compact_admin', 'read_private'],
        }
    }


def test_a_commit_made_by_a_route_is_seen_only_inside_the_tests_transaction(
    client, auth_header, route_db_session
):
    """Protects the ``route_db_session`` fixture, which every route test relies on to leave no rows behind.

    ``GET /api/me`` commits: on a user's first sign-in it saves their ID. The fixture must
    keep that commit inside the test's own transaction, which is rolled back when the test
    ends. So the ID is there when read through the fixture's session, and not there when
    read through a new connection to the database.
    """
    email = generate_unique_email()
    run_on_app_event_loop(client, partial(make_user, route_db_session, email=email, public_id=None))

    async def _get_public_id_of_the_user(session: AsyncSession) -> uuid.UUID | None:
        """Return the user's ID from Cognito, or None when the session sees no ID or no such user."""
        user = await get_user_by_email(session, email)
        return None if user is None else user.public_id

    async def _get_public_id_through_a_new_connection() -> uuid.UUID | None:
        async with app.state.session_factory() as session:
            return await _get_public_id_of_the_user(session)

    client.get('/api/me', headers=auth_header(email))

    public_id_in_the_tests_transaction = run_on_app_event_loop(
        client, partial(_get_public_id_of_the_user, route_db_session)
    )
    assert public_id_in_the_tests_transaction == uuid.uuid5(uuid.NAMESPACE_URL, email)
    assert run_on_app_event_loop(client, _get_public_id_through_a_new_connection) is None


def test_me_for_an_inactive_user_returns_403(client, auth_header, route_db_session):
    email = generate_unique_email()
    run_on_app_event_loop(
        client, partial(make_user, route_db_session, email=email, is_active=False)
    )

    response = client.get('/api/me', headers=auth_header(email))

    assert response.status_code == 403
    assert response.json() == {'code': ErrorCode.UserInactive, 'details': ['User is inactive']}


@pytest.mark.parametrize(
    ('user_fields', 'expected_permissions'),
    [
        ({'role': 'licensee'}, ['manage_own_record']),
        (
            # The grant in MO and the unknown permission are left out.
            {
                'role': 'state_staff',
                'state_code': 'KS',
                'permissions': {
                    'KS': ['write', 'read_private', 'not_a_permission'],
                    'MO': ['admin'],
                },
            },
            ['read_general', 'read_private', 'write'],
        ),
        ({'role': 'compact_admin'}, ['read_general', 'compact_admin', 'read_private']),
        (
            # A user with no state holds grants under COMMISSION_GRANTS_KEY.
            {'role': 'compact_admin', 'permissions': {COMMISSION_GRANTS_KEY: ['read_ssn']}},
            ['read_general', 'compact_admin', 'read_private', 'read_ssn'],
        ),
        (
            # The admin role may not be granted read_ssn, so the grant is left out.
            {'role': 'admin', 'permissions': {COMMISSION_GRANTS_KEY: ['read_ssn']}},
            ['read_general', 'compact_admin', 'system_admin', 'read_private'],
        ),
    ],
    ids=[
        'pa',
        'ks_state_staff_with_grants_in_ks_and_mo',
        'compact_admin',
        'compact_admin_granted_read_ssn',
        'system_admin_granted_read_ssn',
    ],
)
def test_me_returns_the_permissions_of_the_users_role_and_the_grants_held_in_their_own_state(
    client, auth_header, route_db_session, user_fields, expected_permissions
):
    email = generate_unique_email()
    run_on_app_event_loop(
        client,
        partial(
            make_user,
            route_db_session,
            email=email,
            given_name='Robin',
            family_name='Reader',
            **user_fields,
        ),
    )

    response = client.get(
        '/api/me', headers=auth_header(email, get_pool_for_role(user_fields['role']))
    )

    assert response.status_code == 200
    assert response.json() == {
        'data': {
            # The ID auth_header puts in the token for this email, saved at this first sign-in.
            'user_id': str(uuid.uuid5(uuid.NAMESPACE_URL, email)),
            'email': email,
            'given_name': 'Robin',
            'family_name': 'Reader',
            'role': user_fields['role'],
            'state_code': user_fields.get('state_code'),
            'is_active': True,
            'permissions': expected_permissions,
        }
    }
