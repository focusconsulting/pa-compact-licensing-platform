"""A request to change a PA's email sends a code to the new address and a notice to the old one."""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from licensing_api.context import get_system_context
from licensing_api.email_change import code_matches
from licensing_api.notifications import accounts
from licensing_api.repo.domain_event import EventType, emit_event
from licensing_api.repo.email_change import EmailChangeRequest
from licensing_api.repo.practitioner import Practitioner
from licensing_api.repo.user import User
from tests.factories import make_practitioner, make_user
from tests.notification_helpers import run_handler

_NEW_EMAIL = 'pat.new@demo.example'
_NOW = datetime(2026, 12, 16, 15, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _freeze_time(monkeypatch):
    monkeypatch.setattr(accounts, 'utc_now', lambda: _NOW)


async def _make_request_for_pat(session: AsyncSession, **overrides: object) -> EmailChangeRequest:
    """Insert a PA named Pat, whose correspondence email is pat@demo.example, and their open request to change it to ``_NEW_EMAIL``."""
    practitioner: Practitioner = await make_practitioner(
        session, correspondence_email='pat@demo.example'
    )
    user = await session.get(User, practitioner.user_id)
    assert user is not None
    request = EmailChangeRequest(
        user_id=user.id,
        previous_email=user.email,
        new_email=_NEW_EMAIL,
        created_by=practitioner.created_by,
        **overrides,
    )
    session.add(request)
    await session.flush()
    return request


async def test_the_code_goes_to_the_new_address_and_a_notice_to_the_current_one(db_session):
    request = await _make_request_for_pat(db_session)

    queued = await run_handler(
        db_session,
        accounts.send_email_change_code,
        EventType.PRACTITIONER_EMAIL_CHANGE_REQUESTED,
        request,
    )

    (code_email, notice) = queued
    code = code_email[2]['code']
    assert code_email == ('email_change_code', _NEW_EMAIL, {'first_name': 'Pat', 'code': code})
    assert notice == ('email_change_requested_notice', 'pat@demo.example', {'first_name': 'Pat'})


async def test_the_request_keeps_only_the_codes_hash_and_when_it_expires(db_session):
    request = await _make_request_for_pat(db_session)

    ((_, _, context), _) = await run_handler(
        db_session,
        accounts.send_email_change_code,
        EventType.PRACTITIONER_EMAIL_CHANGE_REQUESTED,
        request,
    )

    assert request.code_hash is not None
    assert request.code_hash != context['code']
    assert code_matches(context['code'], request.public_id, request.code_hash)
    assert request.code_expires_at == _NOW + timedelta(minutes=15)


async def test_running_the_handler_a_second_time_sends_no_second_code(db_session):
    request = await _make_request_for_pat(db_session)
    ctx = await get_system_context(db_session)
    event = await emit_event(
        db_session, ctx, EventType.PRACTITIONER_EMAIL_CHANGE_REQUESTED, request
    )
    await accounts.send_email_change_code.run(db_session, ctx, event)
    first_hash = request.code_hash

    queued = await run_handler(
        db_session,
        accounts.send_email_change_code,
        EventType.PRACTITIONER_EMAIL_CHANGE_REQUESTED,
        request,
    )

    assert [template for template, _, _ in queued] == [
        'email_change_code',
        'email_change_requested_notice',
    ]
    assert request.code_hash == first_hash


async def test_a_request_cancelled_before_the_code_was_sent_gets_no_email(db_session):
    request = await _make_request_for_pat(db_session, cancelled_at=_NOW)

    queued = await run_handler(
        db_session,
        accounts.send_email_change_code,
        EventType.PRACTITIONER_EMAIL_CHANGE_REQUESTED,
        request,
    )

    assert (queued, request.code_hash) == ([], None)


async def test_an_address_another_account_has_is_told_so_without_a_code_and_the_request_is_cancelled(
    db_session,
):
    await make_user(db_session, email=_NEW_EMAIL)
    request = await _make_request_for_pat(db_session)

    queued = await run_handler(
        db_session,
        accounts.send_email_change_code,
        EventType.PRACTITIONER_EMAIL_CHANGE_REQUESTED,
        request,
    )

    assert queued == [('email_change_address_in_use', _NEW_EMAIL, {'first_name': None})]
    assert (request.code_hash, request.cancelled_at) == (None, _NOW)
