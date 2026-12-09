"""The signed-in user, the change context, and request IDs (ADR-0009)."""

import logging
import re
import uuid

import pytest
from starlette.requests import Request

from licensing_api.auth import AuthClaims
from licensing_api.context import get_change_context, get_current_user, get_system_context
from licensing_api.errors import AppError, ErrorCode
from tests.factories import get_system_user_id, make_user

# An ID the API makes for a request that came with none it could keep: a random UUID as 32 hex digits.
_GENERATED_REQUEST_ID_PATTERN = re.compile(r'[0-9a-f]{32}')


def _auth_claims(email: str, sub: uuid.UUID | None = None) -> AuthClaims:
    """Return the claims of a token for ``email``. ``sub`` is the account's ID in Cognito, random when not given."""
    return AuthClaims(sub=sub or uuid.uuid4(), email=email)


async def test_current_user_is_found_by_the_tokens_sub_whatever_its_email(db_session):
    sub = uuid.uuid4()
    user = await make_user(db_session, public_id=sub)

    assert await get_current_user(_auth_claims('other@example.com', sub), db_session) is user


async def test_first_sign_in_finds_the_user_by_email_and_saves_the_tokens_sub(db_session):
    user = await make_user(db_session, email='new@example.com')
    claims = _auth_claims('new@example.com')

    assert await get_current_user(claims, db_session) is user
    assert user.public_id == claims.sub


async def test_a_token_whose_email_belongs_to_a_user_with_another_sub_raises_403_user_not_found(
    db_session,
):
    await make_user(db_session, email='shared@example.com', public_id=uuid.uuid4())

    with pytest.raises(AppError) as error:
        await get_current_user(_auth_claims('shared@example.com'), db_session)

    assert (error.value.status_code, error.value.code, error.value.details) == (
        403,
        ErrorCode.UserNotFound,
        ['User not found'],
    )


async def test_a_token_that_matches_no_user_raises_403_user_not_found(db_session):
    with pytest.raises(AppError) as error:
        await get_current_user(_auth_claims('nobody@example.com'), db_session)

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
        await get_current_user(_auth_claims('gone@example.com'), db_session)

    assert (error.value.status_code, error.value.code, error.value.details) == (
        403,
        ErrorCode.UserInactive,
        ['User is inactive'],
    )
    assert user.public_id is None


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
