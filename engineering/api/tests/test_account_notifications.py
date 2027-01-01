"""A request to change a PA's email sends a code to the new address and a notice to the old one."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from licensing_api.context import get_system_context
from licensing_api.email_change import confirmation_code_matches
from licensing_api.events import Handler
from licensing_api.identity import Account, IdentityProvider
from licensing_api.notifications import accounts
from licensing_api.repo.domain_event import EventType, emit_event
from licensing_api.repo.email_change import EmailChangeRequest
from licensing_api.repo.practitioner import Practitioner
from licensing_api.repo.user import User
from tests.factories import make_practitioner, make_user
from tests.notification_helpers import run_handler

_NEW_EMAIL = 'pat.new@demo.example'
_NOW = datetime(2026, 12, 16, 15, 0, tzinfo=timezone.utc)


class _PaUserPoolStub(IdentityProvider):
    """Stands in for the PA user pool: has the account it is given for each email, and reaches nothing."""

    def __init__(self, accounts_by_email: dict[str, Account] | None = None) -> None:
        self._accounts_by_email = accounts_by_email or {}

    async def find_account(self, email: str) -> Account | None:
        return self._accounts_by_email.get(email)


def _build_send_email_change_code_handler(pa_user_pool: _PaUserPoolStub | None = None) -> Handler:
    """Return the handler that sends the code, looking addresses up in ``pa_user_pool``, empty by default."""
    (send_email_change_code,) = accounts.build_account_email_handlers(
        pa_user_pool or _PaUserPoolStub()
    )
    return send_email_change_code


@pytest.fixture(autouse=True)
def _freeze_time(monkeypatch):
    monkeypatch.setattr(accounts, 'utc_now', lambda: _NOW)


async def _make_email_change_request_for_pat(
    session: AsyncSession, cancelled_at: datetime | None = None
) -> EmailChangeRequest:
    """Insert a PA named Pat, whose correspondence email is pat@demo.example, and their request to change it to ``_NEW_EMAIL``.

    The request is open unless ``cancelled_at`` gives the time the PA cancelled it.
    """
    practitioner: Practitioner = await make_practitioner(
        session, correspondence_email='pat@demo.example'
    )
    user = await session.get(User, practitioner.user_id)
    assert user is not None
    request = EmailChangeRequest(
        user_id=user.id,
        new_email=_NEW_EMAIL,
        created_by=practitioner.created_by,
        cancelled_at=cancelled_at,
    )
    session.add(request)
    await session.flush()
    return request


async def test_the_code_goes_to_the_new_address_and_a_notice_to_the_current_one(db_session):
    request = await _make_email_change_request_for_pat(db_session)

    queued = await run_handler(
        db_session,
        _build_send_email_change_code_handler(),
        EventType.PRACTITIONER_EMAIL_CHANGE_REQUESTED,
        request,
    )

    (code_email, notice) = queued
    code = code_email[2]['code']
    assert code_email == ('email_change_code', _NEW_EMAIL, {'first_name': 'Pat', 'code': code})
    assert notice == ('email_change_requested_notice', 'pat@demo.example', {'first_name': 'Pat'})


async def test_the_request_keeps_only_the_codes_hash_and_when_it_expires(db_session):
    request = await _make_email_change_request_for_pat(db_session)

    ((_, _, context), _) = await run_handler(
        db_session,
        _build_send_email_change_code_handler(),
        EventType.PRACTITIONER_EMAIL_CHANGE_REQUESTED,
        request,
    )

    assert request.code_hash is not None
    assert request.code_hash != context['code']
    assert confirmation_code_matches(context['code'], request.public_id, request.code_hash)
    # A code can be used for 15 minutes (email_change.CONFIRMATION_CODE_LIFETIME).
    assert request.code_expires_at == _NOW + timedelta(minutes=15)


async def test_running_the_handler_a_second_time_queues_no_more_email_and_keeps_the_first_code(
    db_session,
):
    request = await _make_email_change_request_for_pat(db_session)
    ctx = await get_system_context(db_session)
    event = await emit_event(
        db_session, ctx, EventType.PRACTITIONER_EMAIL_CHANGE_REQUESTED, request
    )
    await _build_send_email_change_code_handler().run(db_session, ctx, event)
    first_hash = request.code_hash

    queued = await run_handler(
        db_session,
        _build_send_email_change_code_handler(),
        EventType.PRACTITIONER_EMAIL_CHANGE_REQUESTED,
        request,
    )

    # run_handler returns every email queued so far: the two from the first run, and no more.
    assert [template for template, _, _ in queued] == [
        'email_change_code',
        'email_change_requested_notice',
    ]
    assert request.code_hash == first_hash


async def test_a_request_cancelled_before_the_code_was_sent_gets_no_email(db_session):
    request = await _make_email_change_request_for_pat(db_session, cancelled_at=_NOW)

    queued = await run_handler(
        db_session,
        _build_send_email_change_code_handler(),
        EventType.PRACTITIONER_EMAIL_CHANGE_REQUESTED,
        request,
    )

    assert (queued, request.code_hash) == ([], None)


async def test_an_address_another_account_has_is_told_so_and_the_request_stays_open_with_no_code(
    db_session,
):
    await make_user(db_session, email=_NEW_EMAIL)
    request = await _make_email_change_request_for_pat(db_session)

    queued = await run_handler(
        db_session,
        _build_send_email_change_code_handler(),
        EventType.PRACTITIONER_EMAIL_CHANGE_REQUESTED,
        request,
    )

    assert queued == [('email_change_address_in_use', _NEW_EMAIL, {'first_name': None})]
    assert (request.code_hash, request.is_open) == (None, True)


async def test_an_address_only_the_pa_user_pool_has_confirmed_is_told_so_and_the_request_stays_open_with_no_code(
    db_session,
):
    """A PA who registered but never signed in has an account in the pool and no user row yet."""
    request = await _make_email_change_request_for_pat(db_session)
    confirmed_account = Account(id=str(uuid.uuid4()), email_confirmed=True)

    queued = await run_handler(
        db_session,
        _build_send_email_change_code_handler(_PaUserPoolStub({_NEW_EMAIL: confirmed_account})),
        EventType.PRACTITIONER_EMAIL_CHANGE_REQUESTED,
        request,
    )

    assert queued == [('email_change_address_in_use', _NEW_EMAIL, {'first_name': None})]
    assert (request.code_hash, request.is_open) == (None, True)


async def test_asking_for_the_pas_own_sign_in_email_sends_the_code(db_session):
    """The PA's own user row and own account in the pool have the address, and neither counts as another account."""
    request = await _make_email_change_request_for_pat(db_session)
    user = await db_session.get_one(User, request.user_id)
    user.email, user.public_id = _NEW_EMAIL, uuid.uuid4()
    await db_session.flush()

    queued = await run_handler(
        db_session,
        _build_send_email_change_code_handler(
            _PaUserPoolStub({_NEW_EMAIL: Account(id=str(user.public_id), email_confirmed=True)})
        ),
        EventType.PRACTITIONER_EMAIL_CHANGE_REQUESTED,
        request,
    )

    assert [template for template, _, _ in queued] == [
        'email_change_code',
        'email_change_requested_notice',
    ]


async def test_an_address_whose_account_in_the_pa_user_pool_never_confirmed_it_gets_the_code(
    db_session,
):
    request = await _make_email_change_request_for_pat(db_session)
    unconfirmed_account = Account(id=str(uuid.uuid4()), email_confirmed=False)

    queued = await run_handler(
        db_session,
        _build_send_email_change_code_handler(_PaUserPoolStub({_NEW_EMAIL: unconfirmed_account})),
        EventType.PRACTITIONER_EMAIL_CHANGE_REQUESTED,
        request,
    )

    assert [template for template, _, _ in queued] == [
        'email_change_code',
        'email_change_requested_notice',
    ]
