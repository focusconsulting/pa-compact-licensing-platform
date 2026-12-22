"""A PA asks to change their email, and confirms the change with the code sent to the new address."""

from collections.abc import Awaitable, Callable, Iterator
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api import email_change
from licensing_api.__main__ import app
from licensing_api.dependencies import get_pa_identity
from licensing_api.email_change import hash_code
from licensing_api.identity import Account, EmailInUseError, IdentityProvider
from licensing_api.notifications.accounts import account_email_handlers
from licensing_api.repo.audit_log import AuditLogEntry
from licensing_api.repo.domain_event import DomainEvent, EventType
from licensing_api.repo.email_change import EmailChangeRequest
from licensing_api.repo.history import PractitionerHistory
from licensing_api.repo.practitioner import Practitioner
from licensing_api.repo.user import User
from licensing_api.routes import email_change as email_change_routes
from tests.factories import assert_database_rejects, make_practitioner, make_user
from tests.notification_helpers import run_handler

_REQUEST_ENDPOINT = '/api/me/email-change'
_CONFIRM_ENDPOINT = '/api/me/email-change/confirm'
_NEW_EMAIL = 'jordan.new@example.com'
_CODE = '042917'
_CODE_SENT_AT = datetime(2026, 12, 16, 15, 0, tzinfo=timezone.utc)


def _run_on_app_event_loop[T](
    client: TestClient, coroutine_function: Callable[[], Awaitable[T]]
) -> T:
    """Run ``coroutine_function`` on the event loop the app runs on, where ``route_db_session`` lives, and return its result."""
    assert client.portal is not None
    return client.portal.call(coroutine_function)


class RecordingPaIdentity(IdentityProvider):
    """Stands in for the PA user pool: records each email change as (account ID, new email) and reaches nothing.

    With ``address_in_use`` it refuses every change, as Cognito does when another account
    confirmed the address.
    """

    def __init__(self) -> None:
        self.email_changes: list[tuple[str, str]] = []
        self.address_in_use = False

    async def find_account(self, email: str) -> Account | None:
        return None

    async def change_email(self, account_id: str, new_email: str) -> None:
        if self.address_in_use:
            raise EmailInUseError
        self.email_changes.append((account_id, new_email))


@pytest.fixture(autouse=True)
def pa_identity(client) -> Iterator[RecordingPaIdentity]:
    """Put a ``RecordingPaIdentity`` in place of the API's client for the PA user pool for one test."""
    identity = RecordingPaIdentity()
    app.dependency_overrides[get_pa_identity] = lambda: identity
    yield identity
    del app.dependency_overrides[get_pa_identity]


@pytest.fixture
def pa(client, route_db_session) -> tuple[str, Practitioner]:
    """Insert a PA with no correspondence email. Return their sign-in email and practitioner record."""

    async def _insert() -> tuple[str, Practitioner]:
        practitioner = await make_practitioner(route_db_session)
        user = await route_db_session.get(User, practitioner.user_id)
        assert user is not None
        return user.email, practitioner

    return _run_on_app_event_loop(client, _insert)


def _insert_request(
    client: TestClient,
    session: AsyncSession,
    practitioner: Practitioner,
    **overrides: object,
) -> EmailChangeRequest:
    """Insert an open request to change the PA's email to ``_NEW_EMAIL``, whose code ``_CODE`` was sent at ``_CODE_SENT_AT``."""

    async def _insert() -> EmailChangeRequest:
        request = EmailChangeRequest(
            user_id=practitioner.user_id,
            new_email=_NEW_EMAIL,
            created_by=practitioner.created_by,
        )
        request.code_hash = hash_code(_CODE, request.public_id)
        request.code_expires_at = _CODE_SENT_AT + timedelta(minutes=15)
        for name, value in overrides.items():
            setattr(request, name, value)
        session.add(request)
        await session.flush()
        return request

    return _run_on_app_event_loop(client, _insert)


def _fetch_requests(
    client: TestClient, session: AsyncSession, user_id: int
) -> list[EmailChangeRequest]:
    """Read the user's requests again from the database, oldest first."""

    async def _fetch() -> list[EmailChangeRequest]:
        session.expunge_all()
        statement = (
            select(EmailChangeRequest)
            .where(col(EmailChangeRequest.user_id) == user_id)
            .order_by(col(EmailChangeRequest.id))
        )
        return list((await session.scalars(statement)).all())

    return _run_on_app_event_loop(client, _fetch)


def _fetch_event_types(client: TestClient, session: AsyncSession) -> list[tuple[str, str]]:
    """Return every event's type and the table of the record it is about, oldest first."""

    async def _fetch() -> list[tuple[str, str]]:
        statement = select(col(DomainEvent.type), col(DomainEvent.aggregate_type)).order_by(
            col(DomainEvent.id)
        )
        return list((await session.execute(statement)).tuples().all())

    return _run_on_app_event_loop(client, _fetch)


def _freeze_time_at(monkeypatch: pytest.MonkeyPatch, now: datetime) -> None:
    monkeypatch.setattr(email_change_routes, 'utc_now', lambda: now)


def test_asking_to_change_email_returns_202_with_the_new_address_lowercased(
    client, pa_auth_header, route_db_session, pa
):
    email, practitioner = pa

    response = client.post(
        _REQUEST_ENDPOINT, json={'email': ' Jordan.New@Example.com '}, headers=pa_auth_header(email)
    )

    assert response.status_code == 202
    assert response.json()['data']['new_email'] == _NEW_EMAIL
    (request,) = _fetch_requests(client, route_db_session, practitioner.user_id)
    assert (request.new_email, request.is_open, request.code_hash) == (
        _NEW_EMAIL,
        True,
        None,
    )


def test_asking_to_change_email_emits_email_change_requested_about_the_request(
    client, pa_auth_header, route_db_session, pa
):
    email, _ = pa

    client.post(_REQUEST_ENDPOINT, json={'email': _NEW_EMAIL}, headers=pa_auth_header(email))

    assert (
        EventType.PRACTITIONER_EMAIL_CHANGE_REQUESTED.value,
        'email_change_requests',
    ) in _fetch_event_types(client, route_db_session)


def test_asking_for_an_address_another_account_has_returns_202_as_for_any_other(
    client, pa_auth_header, route_db_session, pa
):
    email, _ = pa
    _run_on_app_event_loop(client, lambda: make_user(route_db_session, email=_NEW_EMAIL))

    response = client.post(
        _REQUEST_ENDPOINT, json={'email': _NEW_EMAIL}, headers=pa_auth_header(email)
    )

    assert response.status_code == 202


def test_asking_for_the_email_the_pa_already_has_returns_422(
    client, pa_auth_header, route_db_session, pa
):
    email, _ = pa

    response = client.post(_REQUEST_ENDPOINT, json={'email': email}, headers=pa_auth_header(email))

    assert response.status_code == 422
    assert response.json() == {
        'code': 'VALIDATION_ERROR',
        'details': ['This is already your email'],
    }


@pytest.mark.parametrize(
    ('ask_for', 'correspondence_email'),
    [
        pytest.param(
            'sign_in', 'other@example.com', id='sign_in_email_with_another_correspondence'
        ),
        pytest.param('correspondence', 'other@example.com', id='correspondence_email'),
    ],
)
def test_asking_for_one_of_two_different_emails_returns_202_so_both_become_the_same(
    client, pa_auth_header, route_db_session, ask_for, correspondence_email
):
    """A PA whose correspondence email differs from their sign-in email can make either one both."""

    async def _insert() -> str:
        practitioner = await make_practitioner(
            route_db_session, correspondence_email=correspondence_email
        )
        user = await route_db_session.get(User, practitioner.user_id)
        assert user is not None
        return user.email

    email = _run_on_app_event_loop(client, _insert)
    wanted = email if ask_for == 'sign_in' else correspondence_email

    response = client.post(_REQUEST_ENDPOINT, json={'email': wanted}, headers=pa_auth_header(email))

    assert response.status_code == 202


def test_the_database_refuses_a_second_open_request_for_one_user(client, route_db_session, pa):
    email, practitioner = pa
    _insert_request(client, route_db_session, practitioner)

    async def _insert_a_second_open_request() -> None:
        await assert_database_rejects(
            route_db_session,
            'INSERT INTO email_change_requests (user_id, new_email, created_by, updated_by) '
            'VALUES (:user_id, :email, :user_id, :user_id)',
            {'user_id': practitioner.user_id, 'email': 'second@example.com'},
        )

    _run_on_app_event_loop(client, _insert_a_second_open_request)


@pytest.mark.parametrize('email', ['not-an-email', 'two@at@example.com', ''])
def test_asking_for_something_that_is_not_an_email_returns_422(
    client, pa_auth_header, route_db_session, pa, email
):
    sign_in_email, _ = pa

    response = client.post(
        _REQUEST_ENDPOINT, json={'email': email}, headers=pa_auth_header(sign_in_email)
    )

    assert response.status_code == 422


def test_a_second_request_cancels_the_first_and_leaves_only_itself_open(
    client, pa_auth_header, route_db_session, pa
):
    email, practitioner = pa
    headers = pa_auth_header(email)

    client.post(_REQUEST_ENDPOINT, json={'email': 'first@example.com'}, headers=headers)
    client.post(_REQUEST_ENDPOINT, json={'email': 'second@example.com'}, headers=headers)

    first, second = _fetch_requests(client, route_db_session, practitioner.user_id)
    assert (first.new_email, first.cancelled_at is not None) == ('first@example.com', True)
    assert (second.new_email, second.is_open) == ('second@example.com', True)


def test_a_sixth_request_within_an_hour_returns_429(client, pa_auth_header, route_db_session, pa):
    email, _ = pa
    headers = pa_auth_header(email)
    for number in range(5):
        response = client.post(
            _REQUEST_ENDPOINT, json={'email': f'try{number}@example.com'}, headers=headers
        )
        assert response.status_code == 202

    response = client.post(_REQUEST_ENDPOINT, json={'email': 'try6@example.com'}, headers=headers)

    assert response.status_code == 429
    assert response.json() == {'code': 'RATE_LIMITED', 'details': ['Try again in an hour']}


def test_requests_more_than_an_hour_old_do_not_count_toward_the_limit(
    client, pa_auth_header, route_db_session, pa
):
    email, practitioner = pa
    an_hour_and_a_minute_ago = datetime.now(timezone.utc) - timedelta(minutes=61)
    for _ in range(5):
        _insert_request(
            client,
            route_db_session,
            practitioner,
            created_at=an_hour_and_a_minute_ago,
            cancelled_at=an_hour_and_a_minute_ago,
        )

    response = client.post(
        _REQUEST_ENDPOINT, json={'email': _NEW_EMAIL}, headers=pa_auth_header(email)
    )

    assert response.status_code == 202


def test_confirming_with_no_request_waiting_returns_404(
    client, pa_auth_header, route_db_session, pa
):
    email, _ = pa

    response = client.post(_CONFIRM_ENDPOINT, json={'code': _CODE}, headers=pa_auth_header(email))

    assert response.status_code == 404


def test_confirming_with_the_right_code_changes_the_sign_in_and_correspondence_email(
    client, pa_auth_header, route_db_session, pa, monkeypatch
):
    email, practitioner = pa
    _insert_request(client, route_db_session, practitioner)
    _freeze_time_at(monkeypatch, _CODE_SENT_AT + timedelta(minutes=5))

    response = client.post(_CONFIRM_ENDPOINT, json={'code': _CODE}, headers=pa_auth_header(email))

    assert response.status_code == 200
    assert response.json()['data']['email'] == _NEW_EMAIL

    async def _fetch() -> tuple[str, str | None, int | None]:
        route_db_session.expunge_all()
        user = await route_db_session.get(User, practitioner.user_id)
        record = await route_db_session.get(Practitioner, practitioner.id)
        assert user is not None and record is not None
        return user.email, record.correspondence_email, record.contact_entered_by

    assert _run_on_app_event_loop(client, _fetch) == (_NEW_EMAIL, _NEW_EMAIL, practitioner.user_id)
    (request,) = _fetch_requests(client, route_db_session, practitioner.user_id)
    assert request.confirmed_at == _CODE_SENT_AT + timedelta(minutes=5)


def test_confirming_a_new_sign_in_email_changes_it_in_cognito_for_the_pas_account_id(
    client, pa_auth_header, route_db_session, pa, pa_identity, monkeypatch
):
    email, practitioner = pa
    _insert_request(client, route_db_session, practitioner)
    _freeze_time_at(monkeypatch, _CODE_SENT_AT + timedelta(minutes=5))

    client.post(_CONFIRM_ENDPOINT, json={'code': _CODE}, headers=pa_auth_header(email))

    async def _fetch_account_id() -> str:
        user = await route_db_session.get_one(User, practitioner.user_id)
        return str(user.public_id)

    assert pa_identity.email_changes == [
        (_run_on_app_event_loop(client, _fetch_account_id), _NEW_EMAIL)
    ]


def test_confirming_an_address_cognito_refuses_returns_409_and_changes_no_email(
    client, pa_auth_header, route_db_session, pa, pa_identity, monkeypatch
):
    email, practitioner = pa
    _insert_request(client, route_db_session, practitioner)
    _freeze_time_at(monkeypatch, _CODE_SENT_AT + timedelta(minutes=5))
    pa_identity.address_in_use = True

    response = client.post(_CONFIRM_ENDPOINT, json={'code': _CODE}, headers=pa_auth_header(email))

    async def _fetch() -> tuple[str, str | None]:
        route_db_session.expunge_all()
        user = await route_db_session.get_one(User, practitioner.user_id)
        record = await route_db_session.get_one(Practitioner, practitioner.id)
        return user.email, record.correspondence_email

    assert (response.status_code, response.json()) == (
        409,
        {'code': 'USER_EXISTS', 'details': ['Another account uses this email']},
    )
    assert _run_on_app_event_loop(client, _fetch) == (email, None)
    (request,) = _fetch_requests(client, route_db_session, practitioner.user_id)
    assert request.is_open


def test_confirming_records_history_an_audit_entry_and_both_events(
    client, pa_auth_header, route_db_session, pa, monkeypatch
):
    email, practitioner = pa
    _insert_request(client, route_db_session, practitioner)
    _freeze_time_at(monkeypatch, _CODE_SENT_AT + timedelta(minutes=5))

    client.post(_CONFIRM_ENDPOINT, json={'code': _CODE}, headers=pa_auth_header(email))

    async def _fetch() -> tuple[list[dict | None], list[tuple[dict | None, dict | None]]]:
        history = await route_db_session.scalars(
            select(PractitionerHistory.updated).where(
                col(PractitionerHistory.entity_id) == practitioner.id
            )
        )
        audit = await route_db_session.execute(
            select(col(AuditLogEntry.before), col(AuditLogEntry.after)).where(
                col(AuditLogEntry.action) == 'user.email_changed',
                col(AuditLogEntry.entity_id) == practitioner.user_id,
            )
        )
        return list(history.all()), list(audit.tuples().all())

    history_updates, audit_entries = _run_on_app_event_loop(client, _fetch)
    assert history_updates == [
        {'correspondence_email': _NEW_EMAIL, 'contact_entered_by': practitioner.user_id}
    ]
    assert audit_entries == [({'email': email}, {'email': _NEW_EMAIL})]
    assert _fetch_event_types(client, route_db_session) == [
        (EventType.PRACTITIONER_PROFILE_CHANGED.value, 'practitioners'),
        (EventType.PRACTITIONER_EMAIL_CHANGED.value, 'email_change_requests'),
    ]


def _insert_pa_with_correspondence_email(
    client: TestClient, session: AsyncSession, correspondence_email: str
) -> tuple[str, Practitioner]:
    """Insert a PA whose correspondence email is ``correspondence_email``. Return their sign-in email and practitioner record."""

    async def _insert() -> tuple[str, Practitioner]:
        practitioner = await make_practitioner(session, correspondence_email=correspondence_email)
        user = await session.get_one(User, practitioner.user_id)
        return user.email, practitioner

    return _run_on_app_event_loop(client, _insert)


def test_confirming_the_sign_in_email_makes_it_the_correspondence_email_and_keeps_the_sign_in(
    client, pa_auth_header, route_db_session, monkeypatch
):
    email, practitioner = _insert_pa_with_correspondence_email(
        client, route_db_session, 'other@example.com'
    )
    _insert_request(client, route_db_session, practitioner, new_email=email)
    _freeze_time_at(monkeypatch, _CODE_SENT_AT + timedelta(minutes=5))

    response = client.post(_CONFIRM_ENDPOINT, json={'code': _CODE}, headers=pa_auth_header(email))

    async def _fetch() -> tuple[str, str | None]:
        route_db_session.expunge_all()
        user = await route_db_session.get_one(User, practitioner.user_id)
        record = await route_db_session.get_one(Practitioner, practitioner.id)
        return user.email, record.correspondence_email

    assert response.status_code == 200
    assert _run_on_app_event_loop(client, _fetch) == (email, email)


def test_confirming_the_sign_in_email_makes_no_cognito_call(
    client, pa_auth_header, route_db_session, pa_identity, monkeypatch
):
    email, practitioner = _insert_pa_with_correspondence_email(
        client, route_db_session, 'other@example.com'
    )
    _insert_request(client, route_db_session, practitioner, new_email=email)
    _freeze_time_at(monkeypatch, _CODE_SENT_AT + timedelta(minutes=5))

    client.post(_CONFIRM_ENDPOINT, json={'code': _CODE}, headers=pa_auth_header(email))

    assert pa_identity.email_changes == []


def test_confirming_the_sign_in_email_records_no_sign_in_change(
    client, pa_auth_header, route_db_session, monkeypatch
):
    email, practitioner = _insert_pa_with_correspondence_email(
        client, route_db_session, 'other@example.com'
    )
    _insert_request(client, route_db_session, practitioner, new_email=email)
    _freeze_time_at(monkeypatch, _CODE_SENT_AT + timedelta(minutes=5))

    client.post(_CONFIRM_ENDPOINT, json={'code': _CODE}, headers=pa_auth_header(email))

    async def _fetch_sign_in_email_audit_entries() -> list[int]:
        statement = select(col(AuditLogEntry.id)).where(
            col(AuditLogEntry.action) == 'user.email_changed',
            col(AuditLogEntry.entity_id) == practitioner.user_id,
        )
        return list((await route_db_session.scalars(statement)).all())

    assert _run_on_app_event_loop(client, _fetch_sign_in_email_audit_entries) == []
    assert _fetch_event_types(client, route_db_session) == [
        (EventType.PRACTITIONER_PROFILE_CHANGED.value, 'practitioners')
    ]


@pytest.mark.parametrize(
    ('after_sending', 'expected_status'),
    [
        pytest.param(timedelta(minutes=14, seconds=59), 200, id='at_14_59'),
        pytest.param(timedelta(minutes=15), 422, id='at_15_00'),
    ],
)
def test_the_code_works_for_15_minutes_after_it_is_sent(
    client, pa_auth_header, route_db_session, pa, monkeypatch, after_sending, expected_status
):
    email, practitioner = pa
    _insert_request(client, route_db_session, practitioner)
    _freeze_time_at(monkeypatch, _CODE_SENT_AT + after_sending)

    response = client.post(_CONFIRM_ENDPOINT, json={'code': _CODE}, headers=pa_auth_header(email))

    assert response.status_code == expected_status


@pytest.mark.parametrize(
    'request_fields',
    [
        pytest.param({}, id='wrong_code'),
        pytest.param({'code_hash': None, 'code_expires_at': None}, id='no_code_sent_yet'),
    ],
)
def test_a_wrong_code_or_one_not_yet_sent_returns_422_code_invalid_and_counts_one_attempt(
    client, pa_auth_header, route_db_session, pa, monkeypatch, request_fields
):
    email, practitioner = pa
    _insert_request(client, route_db_session, practitioner, **request_fields)
    _freeze_time_at(monkeypatch, _CODE_SENT_AT)
    code = '999999' if not request_fields else _CODE

    response = client.post(_CONFIRM_ENDPOINT, json={'code': code}, headers=pa_auth_header(email))

    assert response.status_code == 422
    assert response.json() == {
        'code': 'CODE_INVALID',
        'details': ['The code is wrong or has expired'],
    }
    (request,) = _fetch_requests(client, route_db_session, practitioner.user_id)
    assert (request.failed_attempts, request.is_open) == (1, True)


@pytest.mark.parametrize(
    'another_account_has_the_address',
    [pytest.param(True, id='taken_address'), pytest.param(False, id='free_address')],
)
def test_a_wrong_code_returns_the_same_422_whether_or_not_another_account_has_the_address(
    client,
    pa_auth_header,
    route_db_session,
    pa,
    pa_identity,
    monkeypatch,
    another_account_has_the_address,
):
    email, practitioner = pa
    if another_account_has_the_address:
        _run_on_app_event_loop(client, lambda: make_user(route_db_session, email=_NEW_EMAIL))
    monkeypatch.setattr(email_change, 'generate_code', lambda: _CODE)
    headers = pa_auth_header(email)
    client.post(_REQUEST_ENDPOINT, json={'email': _NEW_EMAIL}, headers=headers)
    (request,) = _fetch_requests(client, route_db_session, practitioner.user_id)
    (send_email_change_code,) = account_email_handlers(pa_identity)
    _run_on_app_event_loop(
        client,
        lambda: run_handler(
            route_db_session,
            send_email_change_code,
            EventType.PRACTITIONER_EMAIL_CHANGE_REQUESTED,
            request,
        ),
    )

    response = client.post(_CONFIRM_ENDPOINT, json={'code': '999999'}, headers=headers)

    assert (response.status_code, response.json()) == (
        422,
        {'code': 'CODE_INVALID', 'details': ['The code is wrong or has expired']},
    )


def test_the_fifth_wrong_code_cancels_the_request_so_even_the_right_code_then_returns_404(
    client, pa_auth_header, route_db_session, pa, monkeypatch
):
    email, practitioner = pa
    _insert_request(client, route_db_session, practitioner, failed_attempts=4)
    _freeze_time_at(monkeypatch, _CODE_SENT_AT)
    headers = pa_auth_header(email)

    fifth = client.post(_CONFIRM_ENDPOINT, json={'code': '999999'}, headers=headers)
    right = client.post(_CONFIRM_ENDPOINT, json={'code': _CODE}, headers=headers)

    assert (fifth.status_code, right.status_code) == (422, 404)
    (request,) = _fetch_requests(client, route_db_session, practitioner.user_id)
    assert (request.failed_attempts, request.cancelled_at) == (5, _CODE_SENT_AT)


def test_confirming_an_address_another_account_took_since_the_request_returns_409(
    client, pa_auth_header, route_db_session, pa, monkeypatch
):
    email, practitioner = pa
    _insert_request(client, route_db_session, practitioner)
    _run_on_app_event_loop(client, lambda: make_user(route_db_session, email=_NEW_EMAIL))
    _freeze_time_at(monkeypatch, _CODE_SENT_AT)

    response = client.post(_CONFIRM_ENDPOINT, json={'code': _CODE}, headers=pa_auth_header(email))

    assert response.status_code == 409
    assert response.json() == {
        'code': 'USER_EXISTS',
        'details': ['Another account uses this email'],
    }


@pytest.mark.parametrize('code', ['12345', '1234567', 'abcdef'])
def test_confirming_with_something_that_is_not_six_digits_returns_422(
    client, pa_auth_header, route_db_session, pa, code
):
    email, _ = pa

    response = client.post(_CONFIRM_ENDPOINT, json={'code': code}, headers=pa_auth_header(email))

    assert response.status_code == 422
    assert response.json()['code'] == 'VALIDATION_ERROR'
