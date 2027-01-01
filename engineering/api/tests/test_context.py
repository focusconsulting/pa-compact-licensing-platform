"""The signed-in user, the change context, and request IDs (ADR-0009).

PAs and staff sign in to separate Cognito user pools, the PA pool and the staff pool. A token
says which pool it came from, and its ``sub`` is the ID Cognito gives the account.
"""

import logging
import re
import uuid

import pytest
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select
from starlette.requests import Request

from licensing_api.auth import AuthClaims
from licensing_api.config import UserPool
from licensing_api.context import get_change_context, get_current_user, get_system_context
from licensing_api.errors import AppError, ErrorCode
from licensing_api.practitioners import register_practitioner
from licensing_api.repo.domain_event import DomainEvent, EventType
from licensing_api.repo.history import PractitionerHistory
from licensing_api.repo.practitioner import Practitioner
from licensing_api.repo.user import User, get_user_by_email, get_user_by_public_id
from tests.factories import generate_unique_email, get_system_user_id, make_user
from tests.route_helpers import run_on_app_event_loop

# An ID the API makes for a request that came with none it could keep: a random UUID as 32 hex digits.
_GENERATED_REQUEST_ID_PATTERN = re.compile(r'[0-9a-f]{32}')


def _build_auth_claims(
    email: str, sub: uuid.UUID | None = None, pool: UserPool = UserPool.STAFF
) -> AuthClaims:
    """Return the claims of a token for ``email`` from ``pool``. ``sub`` is the account's ID in Cognito, random when not given."""
    return AuthClaims(sub=sub or uuid.uuid4(), email=email, pool=pool)


def _build_empty_request() -> Request:
    """Return a request with no headers and no state, for calling a FastAPI dependency directly."""
    return Request({'type': 'http', 'state': {}})


def _get_token_sub_for_email(email: str) -> uuid.UUID:
    """Return the Cognito account ID the ``auth_header`` fixtures put in a token for ``email``."""
    return uuid.uuid5(uuid.NAMESPACE_URL, email)


async def _count_registration_records(session: AsyncSession, email: str) -> dict[str, int]:
    """Return how many users have ``email``, and how many practitioner records and ``practitioner.registered`` events belong to them."""
    user_ids = select(col(User.id)).where(func.lower(col(User.email)) == email.lower())
    practitioner_ids = select(col(Practitioner.id)).where(col(Practitioner.user_id).in_(user_ids))
    users = await session.scalar(select(func.count()).select_from(user_ids.subquery()))
    practitioners = await session.scalar(
        select(func.count()).select_from(practitioner_ids.subquery())
    )
    events = await session.scalar(
        select(func.count()).where(
            col(DomainEvent.type) == EventType.PRACTITIONER_REGISTERED,
            col(DomainEvent.aggregate_id).in_(practitioner_ids),
        )
    )
    return {
        'users': users or 0,
        'practitioners': practitioners or 0,
        'registered_events': events or 0,
    }


async def _fetch_user_and_practitioner_by_email(
    session: AsyncSession, email: str
) -> tuple[User, Practitioner]:
    """Return the user with ``email`` and that user's practitioner record. Fails when either is missing."""
    user = await get_user_by_email(session, email)
    assert user is not None
    practitioner = (
        await session.scalars(select(Practitioner).where(col(Practitioner.user_id) == user.id))
    ).one()
    return user, practitioner


async def test_current_user_is_found_by_the_tokens_sub_whatever_its_email(db_session):
    sub = uuid.uuid4()
    user = await make_user(db_session, public_id=sub)

    assert (
        await get_current_user(
            _build_empty_request(), _build_auth_claims('other@example.com', sub), db_session
        )
        is user
    )


async def test_first_sign_in_finds_the_user_by_email_and_saves_the_tokens_sub(db_session):
    user = await make_user(db_session, email='new@example.com')
    claims = _build_auth_claims('new@example.com')

    assert await get_current_user(_build_empty_request(), claims, db_session) is user
    assert user.public_id == claims.sub


async def test_a_token_whose_email_belongs_to_a_user_with_another_sub_raises_403_user_not_found(
    db_session,
):
    await make_user(db_session, email='shared@example.com', public_id=uuid.uuid4())

    with pytest.raises(AppError) as error:
        await get_current_user(
            _build_empty_request(), _build_auth_claims('shared@example.com'), db_session
        )

    assert (error.value.status_code, error.value.code, error.value.details) == (
        403,
        ErrorCode.UserNotFound,
        ['User not found'],
    )


async def test_a_token_that_matches_no_user_raises_403_user_not_found(db_session):
    with pytest.raises(AppError) as error:
        await get_current_user(
            _build_empty_request(), _build_auth_claims('nobody@example.com'), db_session
        )

    assert (error.value.status_code, error.value.code, error.value.details) == (
        403,
        ErrorCode.UserNotFound,
        ['User not found'],
    )


async def test_an_inactive_users_first_sign_in_raises_403_user_inactive_and_saves_no_sub(
    db_session,
):
    user = await make_user(db_session, email='gone@example.com', is_active=False)

    with pytest.raises(AppError) as error:
        await get_current_user(
            _build_empty_request(), _build_auth_claims('gone@example.com'), db_session
        )

    assert (error.value.status_code, error.value.code, error.value.details) == (
        403,
        ErrorCode.UserInactive,
        ['User is inactive'],
    )
    assert user.public_id is None


def test_a_pa_pool_token_with_no_user_creates_a_pa_and_returns_them(
    client, pa_auth_header, route_db_session
):
    email = generate_unique_email()

    response = client.get('/api/me', headers=pa_auth_header(email))

    assert response.status_code == 200
    assert response.json() == {
        'data': {
            'user_id': str(_get_token_sub_for_email(email)),
            'email': email,
            'given_name': None,
            'family_name': None,
            'role': 'licensee',
            'state_code': None,
            'is_active': True,
            'permissions': ['manage_own_record'],
        }
    }


def test_a_new_pas_first_request_records_the_system_user_as_creator_of_their_user_and_practitioner(
    client, pa_auth_header, route_db_session
):
    email = generate_unique_email()

    client.get('/api/me', headers=pa_auth_header(email))

    user, practitioner = run_on_app_event_loop(
        client, lambda: _fetch_user_and_practitioner_by_email(route_db_session, email)
    )
    system_user_id = run_on_app_event_loop(client, lambda: get_system_user_id(route_db_session))
    assert (user.created_by, practitioner.created_by) == (system_user_id, system_user_id)


def test_a_new_pas_first_request_writes_one_practitioner_history_row_with_no_previous_values(
    client, pa_auth_header, route_db_session
):
    email = generate_unique_email()

    client.get('/api/me', headers=pa_auth_header(email))

    async def _fetch_practitioner_id_and_history() -> tuple[int | None, list[PractitionerHistory]]:
        _, practitioner = await _fetch_user_and_practitioner_by_email(route_db_session, email)
        history = await route_db_session.scalars(
            select(PractitionerHistory).where(col(PractitionerHistory.entity_id) == practitioner.id)
        )
        return practitioner.id, list(history.all())

    practitioner_id, history = run_on_app_event_loop(client, _fetch_practitioner_id_and_history)
    system_user_id = run_on_app_event_loop(client, lambda: get_system_user_id(route_db_session))
    assert [
        row.model_dump(include={'entity_id', 'changed_by', 'previous', 'removed'})
        for row in history
    ] == [
        {
            'entity_id': practitioner_id,
            'changed_by': system_user_id,
            'previous': None,
            'removed': None,
        }
    ]


def test_a_new_pas_first_request_emits_one_practitioner_registered_event(
    client, pa_auth_header, route_db_session
):
    email = generate_unique_email()

    client.get('/api/me', headers=pa_auth_header(email))

    assert run_on_app_event_loop(
        client, lambda: _count_registration_records(route_db_session, email)
    ) == {
        'users': 1,
        'practitioners': 1,
        'registered_events': 1,
    }


def test_a_new_pas_first_request_logs_that_they_registered_with_their_practitioner_id_and_not_their_email(
    client, pa_auth_header, route_db_session, caplog
):
    email = generate_unique_email()

    with caplog.at_level(logging.INFO, logger='licensing_api.practitioners'):
        client.get('/api/me', headers=pa_auth_header(email))

    _, practitioner = run_on_app_event_loop(
        client, lambda: _fetch_user_and_practitioner_by_email(route_db_session, email)
    )
    records = [r for r in caplog.records if r.name == 'licensing_api.practitioners']
    assert [(r.getMessage(), r.practitioner_id, r.outcome) for r in records] == [
        ('practitioner registered', practitioner.id, 'registered')
    ]
    assert email not in caplog.text


def test_a_pas_second_request_creates_no_more_records(client, pa_auth_header, route_db_session):
    email = generate_unique_email()

    first = client.get('/api/me', headers=pa_auth_header(email))
    second = client.get('/api/me', headers=pa_auth_header(email))

    assert second.json() == first.json()
    assert run_on_app_event_loop(
        client, lambda: _count_registration_records(route_db_session, email)
    ) == {
        'users': 1,
        'practitioners': 1,
        'registered_events': 1,
    }


def test_a_pa_pool_token_with_a_staff_members_email_returns_403_user_not_found_and_creates_nothing(
    client, pa_auth_header, route_db_session
):
    email = generate_unique_email()
    ks_state_staff = run_on_app_event_loop(
        client,
        lambda: make_user(route_db_session, email=email, role='state_staff', state_code='KS'),
    )

    response = client.get('/api/me', headers=pa_auth_header(email))

    assert (response.status_code, response.json()) == (
        403,
        {'code': ErrorCode.UserNotFound, 'details': ['User not found']},
    )
    assert ks_state_staff.public_id is None
    assert run_on_app_event_loop(
        client, lambda: _count_registration_records(route_db_session, email)
    ) == {
        'users': 1,
        'practitioners': 0,
        'registered_events': 0,
    }


def test_a_pa_pool_token_with_a_staff_members_email_in_other_letter_case_returns_403_user_not_found_and_creates_nothing(
    client, pa_auth_header, route_db_session
):
    email = generate_unique_email()
    run_on_app_event_loop(
        client,
        lambda: make_user(route_db_session, email=email, role='state_staff', state_code='KS'),
    )

    response = client.get('/api/me', headers=pa_auth_header(email.upper()))

    assert (response.status_code, response.json()) == (
        403,
        {'code': ErrorCode.UserNotFound, 'details': ['User not found']},
    )
    assert run_on_app_event_loop(
        client, lambda: _count_registration_records(route_db_session, email)
    ) == {
        'users': 1,
        'practitioners': 0,
        'registered_events': 0,
    }


def test_a_staff_pool_token_for_a_pas_account_returns_403_user_not_found(
    client, auth_header, pa_auth_header, route_db_session
):
    email = generate_unique_email()
    client.get('/api/me', headers=pa_auth_header(email))

    response = client.get('/api/me', headers=auth_header(email))

    assert (response.status_code, response.json()) == (
        403,
        {'code': ErrorCode.UserNotFound, 'details': ['User not found']},
    )


def test_a_staff_pool_token_with_no_user_returns_403_user_not_found_and_creates_nothing(
    client, auth_header, route_db_session
):
    email = generate_unique_email()

    response = client.get('/api/me', headers=auth_header(email))

    assert (response.status_code, response.json()) == (
        403,
        {'code': ErrorCode.UserNotFound, 'details': ['User not found']},
    )
    assert run_on_app_event_loop(
        client, lambda: _count_registration_records(route_db_session, email)
    ) == {
        'users': 0,
        'practitioners': 0,
        'registered_events': 0,
    }


async def test_a_pa_pool_token_for_a_pa_who_has_never_signed_in_saves_the_tokens_sub_on_their_existing_user(
    db_session,
):
    pa = await make_user(db_session, email='seeded.pa@example.com', role='licensee')
    claims = _build_auth_claims('seeded.pa@example.com', pool=UserPool.PA)

    assert await get_current_user(_build_empty_request(), claims, db_session) is pa
    assert pa.public_id == claims.sub


async def test_a_pa_pool_token_for_a_staff_user_who_has_never_signed_in_raises_403_and_saves_no_sub(
    db_session,
):
    compact_admin = await make_user(
        db_session, email='never.signed.in.admin@example.com', role='compact_admin'
    )

    with pytest.raises(AppError) as error:
        await get_current_user(
            _build_empty_request(),
            _build_auth_claims('never.signed.in.admin@example.com', pool=UserPool.PA),
            db_session,
        )

    assert (error.value.status_code, error.value.code, error.value.details) == (
        403,
        ErrorCode.UserNotFound,
        ['User not found'],
    )
    assert compact_admin.public_id is None


async def test_a_staff_pool_token_for_a_pa_who_has_never_signed_in_raises_403_and_saves_no_sub(
    db_session,
):
    pa = await make_user(db_session, email='never.signed.in.pa@example.com', role='licensee')

    with pytest.raises(AppError) as error:
        await get_current_user(
            _build_empty_request(), _build_auth_claims('never.signed.in.pa@example.com'), db_session
        )

    assert (error.value.status_code, error.value.code, error.value.details) == (
        403,
        ErrorCode.UserNotFound,
        ['User not found'],
    )
    assert pa.public_id is None


async def test_registering_a_pa_whose_account_another_request_has_just_registered_returns_that_user(
    db_session,
):
    """Two first requests from one PA can both find no user. The second to insert one gets the first's."""
    claims = _build_auth_claims('racing.pa@example.com', pool=UserPool.PA)
    user_registered_first = await make_user(
        db_session, email='racing.pa@example.com', role='licensee', public_id=claims.sub
    )

    registered = await register_practitioner(
        db_session, await get_system_context(db_session), claims
    )

    assert registered is user_registered_first
    assert await get_user_by_public_id(db_session, claims.sub) is user_registered_first
    assert await _count_registration_records(db_session, 'racing.pa@example.com') == {
        'users': 1,
        'practitioners': 0,
        'registered_events': 0,
    }


async def test_change_context_uses_the_callers_id_and_the_request_id(db_session):
    user = await make_user(db_session)
    request = Request({'type': 'http', 'state': {'request_id': 'req-4'}})

    ctx = await get_change_context(request, user)

    assert (ctx.user_id, ctx.request_id) == (user.id, 'req-4')


async def test_system_context_holds_the_system_users_id_and_the_given_request_id(db_session):
    ctx = await get_system_context(db_session, 'job-1')

    assert (ctx.user_id, ctx.request_id) == (await get_system_user_id(db_session), 'job-1')


def test_a_request_with_no_request_id_gets_a_new_random_one_on_its_response(client):
    response = client.get('/api/health/live')

    assert _GENERATED_REQUEST_ID_PATTERN.fullmatch(response.headers['X-Request-ID'])


def test_a_valid_inbound_request_id_is_returned_on_the_response(client):
    response = client.get('/api/health/live', headers={'X-Request-ID': '1-abc.def_9'})

    assert response.headers['X-Request-ID'] == '1-abc.def_9'


@pytest.mark.parametrize(
    'inbound_request_id',
    ['has spaces', 'x' * 129, 'line\nbreak'],
    ids=['spaces', 'longer_than_128_characters', 'line_break'],
)
def test_an_unsafe_inbound_request_id_is_replaced_with_a_new_random_one(client, inbound_request_id):
    response = client.get('/api/health/live', headers={'X-Request-ID': inbound_request_id})

    assert _GENERATED_REQUEST_ID_PATTERN.fullmatch(response.headers['X-Request-ID'])


def test_the_request_log_line_carries_the_request_id(client, caplog):
    with caplog.at_level(logging.INFO, logger='licensing_api.request_logger'):
        response = client.get('/api/health/live', headers={'X-Request-ID': 'trace-123'})

    assert response.headers['X-Request-ID'] == 'trace-123'
    request_log_lines = [r for r in caplog.records if r.name == 'licensing_api.request_logger']
    assert [line.request_id for line in request_log_lines] == ['trace-123']
