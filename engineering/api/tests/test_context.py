"""The signed-in user, the change context, and request IDs (ADR-0009)."""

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
from tests.factories import get_system_user_id, make_user

# An ID the API makes for a request that came with none it could keep: a random UUID as 32 hex digits.
_GENERATED_REQUEST_ID_PATTERN = re.compile(r'[0-9a-f]{32}')


def _auth_claims(
    email: str, sub: uuid.UUID | None = None, pool: UserPool = UserPool.STAFF
) -> AuthClaims:
    """Return the claims of a token for ``email`` from ``pool``. ``sub`` is the account's ID in Cognito, random when not given."""
    return AuthClaims(sub=sub or uuid.uuid4(), email=email, pool=pool)


def _build_empty_request() -> Request:
    """Return a request with no request ID, which ``get_current_user`` reads only when it registers a new PA."""
    return Request({'type': 'http', 'state': {}})


def _sub_of(email: str) -> uuid.UUID:
    """Return the ``sub``, the account's ID in Cognito, that the ``auth_header`` fixtures put in a token for ``email``."""
    return uuid.uuid5(uuid.NAMESPACE_URL, email)


def _unique_email() -> str:
    return f'{uuid.uuid4().hex}@example.com'


async def _count_registration_records(session: AsyncSession, email: str) -> tuple[int, int, int]:
    """Return how many users have ``email``, and how many practitioner records and registration events belong to them."""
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
    return users or 0, practitioners or 0, events or 0


async def test_current_user_is_found_by_the_tokens_sub_whatever_its_email(db_session):
    sub = uuid.uuid4()
    user = await make_user(db_session, public_id=sub)

    assert (
        await get_current_user(
            _build_empty_request(), _auth_claims('other@example.com', sub), db_session
        )
        is user
    )


async def test_first_sign_in_finds_the_user_by_email_and_saves_the_tokens_sub(db_session):
    user = await make_user(db_session, email='new@example.com')
    claims = _auth_claims('new@example.com')

    assert await get_current_user(_build_empty_request(), claims, db_session) is user
    assert user.public_id == claims.sub


async def test_a_token_whose_email_belongs_to_a_user_with_another_sub_raises_403_user_not_found(
    db_session,
):
    await make_user(db_session, email='shared@example.com', public_id=uuid.uuid4())

    with pytest.raises(AppError) as error:
        await get_current_user(
            _build_empty_request(), _auth_claims('shared@example.com'), db_session
        )

    assert (error.value.status_code, error.value.code, error.value.details) == (
        403,
        ErrorCode.UserNotFound,
        ['User not found'],
    )


async def test_a_token_that_matches_no_user_raises_403_user_not_found(db_session):
    with pytest.raises(AppError) as error:
        await get_current_user(
            _build_empty_request(), _auth_claims('nobody@example.com'), db_session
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
        await get_current_user(_build_empty_request(), _auth_claims('gone@example.com'), db_session)

    assert (error.value.status_code, error.value.code, error.value.details) == (
        403,
        ErrorCode.UserInactive,
        ['User is inactive'],
    )
    assert user.public_id is None


def test_a_pa_pool_token_with_no_user_creates_a_pa_and_returns_them(
    client, pa_auth_header, route_db_session
):
    email = _unique_email()

    response = client.get('/api/me', headers=pa_auth_header(email))

    assert response.status_code == 200
    assert response.json() == {
        'data': {
            'user_id': str(_sub_of(email)),
            'email': email,
            'given_name': None,
            'family_name': None,
            'role': 'licensee',
            'state_code': None,
            'is_active': True,
            'permissions': ['manage_own_record'],
        }
    }


def test_a_new_pas_first_request_writes_their_practitioner_record_its_history_and_one_registered_event(
    client, pa_auth_header, route_db_session
):
    email = _unique_email()

    client.get('/api/me', headers=pa_auth_header(email))

    async def _fetch_user_practitioner_history_and_events() -> tuple[
        User, Practitioner, list[PractitionerHistory], list[DomainEvent]
    ]:
        user = await get_user_by_email(route_db_session, email)
        assert user is not None
        practitioner = (
            await route_db_session.scalars(
                select(Practitioner).where(col(Practitioner.user_id) == user.id)
            )
        ).one()
        history = (
            await route_db_session.scalars(
                select(PractitionerHistory).where(
                    col(PractitionerHistory.entity_id) == practitioner.id
                )
            )
        ).all()
        events = (
            await route_db_session.scalars(
                select(DomainEvent).where(
                    col(DomainEvent.aggregate_type) == 'practitioners',
                    col(DomainEvent.aggregate_id) == practitioner.id,
                )
            )
        ).all()
        return user, practitioner, list(history), list(events)

    user, practitioner, history, events = client.portal.call(
        _fetch_user_practitioner_history_and_events
    )
    system_user_id = client.portal.call(get_system_user_id, route_db_session)

    assert (user.created_by, practitioner.created_by) == (system_user_id, system_user_id)
    assert [(row.changed_by, row.previous) for row in history] == [(system_user_id, None)]
    assert [event.type for event in events] == [EventType.PRACTITIONER_REGISTERED]


def test_a_new_pas_first_request_logs_that_they_registered_with_their_practitioner_id_and_not_their_email(
    client, pa_auth_header, route_db_session, caplog
):
    email = _unique_email()

    with caplog.at_level(logging.INFO, logger='licensing_api.practitioners'):
        client.get('/api/me', headers=pa_auth_header(email))

    async def _fetch_practitioner_id() -> int | None:
        user = await get_user_by_email(route_db_session, email)
        assert user is not None
        return await route_db_session.scalar(
            select(col(Practitioner.id)).where(col(Practitioner.user_id) == user.id)
        )

    records = [r for r in caplog.records if r.name == 'licensing_api.practitioners']
    assert [(r.getMessage(), r.practitioner_id, r.outcome) for r in records] == [
        ('practitioner registered', client.portal.call(_fetch_practitioner_id), 'registered')
    ]
    assert email not in caplog.text


def test_a_pas_second_request_creates_no_more_records(client, pa_auth_header, route_db_session):
    email = _unique_email()

    first = client.get('/api/me', headers=pa_auth_header(email))
    second = client.get('/api/me', headers=pa_auth_header(email))

    assert second.json() == first.json()
    assert client.portal.call(_count_registration_records, route_db_session, email) == (1, 1, 1)


def test_a_pa_pool_token_with_a_staff_members_email_returns_403_user_not_found_and_creates_nothing(
    client, pa_auth_header, route_db_session
):
    email = _unique_email()
    staff = client.portal.call(
        lambda: make_user(route_db_session, email=email, role='state_staff', state_code='KS')
    )

    response = client.get('/api/me', headers=pa_auth_header(email))

    assert (response.status_code, response.json()) == (
        403,
        {'code': ErrorCode.UserNotFound, 'details': ['User not found']},
    )
    assert staff.public_id is None
    assert client.portal.call(_count_registration_records, route_db_session, email) == (1, 0, 0)


def test_a_pa_pool_token_with_a_staff_members_email_in_other_letter_case_returns_403_user_not_found_and_creates_nothing(
    client, pa_auth_header, route_db_session
):
    email = _unique_email()
    client.portal.call(
        lambda: make_user(route_db_session, email=email, role='state_staff', state_code='KS')
    )

    response = client.get('/api/me', headers=pa_auth_header(email.upper()))

    assert (response.status_code, response.json()) == (
        403,
        {'code': ErrorCode.UserNotFound, 'details': ['User not found']},
    )
    assert client.portal.call(_count_registration_records, route_db_session, email) == (1, 0, 0)


def test_a_staff_pool_token_for_a_pas_account_returns_403_user_not_found(
    client, auth_header, pa_auth_header, route_db_session
):
    email = _unique_email()
    client.get('/api/me', headers=pa_auth_header(email))

    response = client.get('/api/me', headers=auth_header(email))

    assert (response.status_code, response.json()) == (
        403,
        {'code': ErrorCode.UserNotFound, 'details': ['User not found']},
    )


def test_a_staff_pool_token_with_no_user_returns_403_user_not_found_and_creates_nothing(
    client, auth_header, route_db_session
):
    email = _unique_email()

    response = client.get('/api/me', headers=auth_header(email))

    assert (response.status_code, response.json()) == (
        403,
        {'code': ErrorCode.UserNotFound, 'details': ['User not found']},
    )
    assert client.portal.call(_count_registration_records, route_db_session, email) == (0, 0, 0)


async def test_a_pa_pool_token_for_a_pa_who_has_never_signed_in_links_their_existing_user(
    db_session,
):
    pa = await make_user(db_session, email='seeded.pa@example.com', role='licensee')
    claims = _auth_claims('seeded.pa@example.com', pool=UserPool.PA)

    assert await get_current_user(_build_empty_request(), claims, db_session) is pa
    assert pa.public_id == claims.sub


async def test_a_pa_pool_token_for_an_unlinked_staff_user_raises_403_and_links_nothing(
    db_session,
):
    staff = await make_user(db_session, email='unlinked.staff@example.com', role='compact_admin')

    with pytest.raises(AppError) as error:
        await get_current_user(
            _build_empty_request(),
            _auth_claims('unlinked.staff@example.com', pool=UserPool.PA),
            db_session,
        )

    assert (error.value.status_code, error.value.code) == (403, ErrorCode.UserNotFound)
    assert staff.public_id is None


async def test_a_staff_pool_token_for_an_unlinked_pa_raises_403_and_links_nothing(db_session):
    pa = await make_user(db_session, email='unlinked.pa@example.com', role='licensee')

    with pytest.raises(AppError) as error:
        await get_current_user(
            _build_empty_request(), _auth_claims('unlinked.pa@example.com'), db_session
        )

    assert (error.value.status_code, error.value.code) == (403, ErrorCode.UserNotFound)
    assert pa.public_id is None


async def test_registering_a_pa_whose_account_another_request_has_just_registered_returns_that_user(
    db_session,
):
    """Two first requests from one PA can both find no user. The second to insert one gets the first's."""
    claims = _auth_claims('racing.pa@example.com', pool=UserPool.PA)
    first = await make_user(
        db_session, email='racing.pa@example.com', role='licensee', public_id=claims.sub
    )

    registered = await register_practitioner(
        db_session, await get_system_context(db_session), claims
    )

    assert registered is first
    assert await get_user_by_public_id(db_session, claims.sub) is first
    assert await _count_registration_records(db_session, 'racing.pa@example.com') == (1, 0, 0)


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
    'inbound',
    ['has spaces', 'x' * 129, 'line\nbreak'],
    ids=['spaces', 'longer_than_128_characters', 'line_break'],
)
def test_an_unsafe_inbound_request_id_is_replaced_with_a_new_random_one(client, inbound):
    response = client.get('/api/health/live', headers={'X-Request-ID': inbound})

    assert _GENERATED_REQUEST_ID_PATTERN.fullmatch(response.headers['X-Request-ID'])


def test_the_request_log_line_carries_the_request_id(client, caplog):
    with caplog.at_level(logging.INFO, logger='licensing_api.request_logger'):
        response = client.get('/api/health/live', headers={'X-Request-ID': 'trace-123'})

    assert response.headers['X-Request-ID'] == 'trace-123'
    request_log_lines = [r for r in caplog.records if r.name == 'licensing_api.request_logger']
    assert [line.request_id for line in request_log_lines] == ['trace-123']
