"""A PA asks to change their email, and confirms the change with the code sent to the new address."""

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api import email_change
from licensing_api.__main__ import app
from licensing_api.dependencies import get_pa_identity
from licensing_api.email_change import hash_confirmation_code
from licensing_api.identity import Account, EmailInUseError, IdentityProvider
from licensing_api.notifications.accounts import build_account_email_handlers
from licensing_api.repo.audit_log import AuditLogEntry
from licensing_api.repo.domain_event import DomainEvent, EventType
from licensing_api.repo.email_change import EmailChangeRequest
from licensing_api.repo.history import PractitionerHistory
from licensing_api.repo.practitioner import Practitioner
from licensing_api.repo.user import User
from licensing_api.routes import email_change as email_change_routes
from tests.factories import assert_database_rejects, make_user
from tests.notification_helpers import run_handler
from tests.route_helpers import make_pa_with_sign_in_email_on_app_event_loop, run_on_app_event_loop

_EMAIL_CHANGE_ENDPOINT = '/api/me/email-change'
_CONFIRM_EMAIL_CHANGE_ENDPOINT = '/api/me/email-change/confirm'
_NEW_EMAIL = 'jordan.new@example.com'
_CONFIRMATION_CODE = '042917'
_WRONG_CONFIRMATION_CODE = '999999'
_CODE_SENT_AT = datetime(2026, 12, 16, 15, 0, tzinfo=timezone.utc)
_CODE_INVALID_RESPONSE = {'code': 'CODE_INVALID', 'details': ['The code is wrong or has expired']}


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


def _insert_pa_with_correspondence_email(
    client: TestClient, session: AsyncSession, correspondence_email: str | None
) -> tuple[str, Practitioner]:
    """Insert a PA whose correspondence email is ``correspondence_email``, or who has none when it is None.

    Return their sign-in email and practitioner record.
    """

    return make_pa_with_sign_in_email_on_app_event_loop(
        client, session, correspondence_email=correspondence_email
    )


@pytest.fixture
def pa(client, route_db_session) -> tuple[str, Practitioner]:
    """Insert a PA with no correspondence email. Return their sign-in email and practitioner record."""
    return _insert_pa_with_correspondence_email(client, route_db_session, None)


def _insert_email_change_request(
    client: TestClient,
    session: AsyncSession,
    practitioner: Practitioner,
    **overrides: object,
) -> EmailChangeRequest:
    """Insert an open request to change the PA's email to ``_NEW_EMAIL``, whose code ``_CONFIRMATION_CODE`` was sent at ``_CODE_SENT_AT``.

    The code is good for 15 minutes from then. ``overrides`` replaces fields of the request.
    """

    async def _insert_request_row() -> EmailChangeRequest:
        request = EmailChangeRequest(
            user_id=practitioner.user_id,
            new_email=_NEW_EMAIL,
            created_by=practitioner.created_by,
        )
        request.code_hash = hash_confirmation_code(_CONFIRMATION_CODE, request.public_id)
        request.code_expires_at = _CODE_SENT_AT + timedelta(minutes=15)
        for name, value in overrides.items():
            setattr(request, name, value)
        session.add(request)
        await session.flush()
        return request

    return run_on_app_event_loop(client, _insert_request_row)


def _fetch_email_change_requests(
    client: TestClient, session: AsyncSession, user_id: int
) -> list[EmailChangeRequest]:
    """Read the user's requests to change their email again from the database, oldest first."""

    async def _select_email_change_requests() -> list[EmailChangeRequest]:
        session.expunge_all()
        statement = (
            select(EmailChangeRequest)
            .where(col(EmailChangeRequest.user_id) == user_id)
            .order_by(col(EmailChangeRequest.id))
        )
        return list((await session.scalars(statement)).all())

    return run_on_app_event_loop(client, _select_email_change_requests)


def _pick_request_outcome_fields(request: EmailChangeRequest) -> dict[str, object]:
    """Return the fields of the request that a route changes, leaving out its keys and the columns that say who wrote it and when."""
    return request.model_dump(
        include={
            'new_email',
            'code_hash',
            'code_expires_at',
            'failed_attempts',
            'confirmed_at',
            'cancelled_at',
        }
    )


def _fetch_event_types_and_tables(
    client: TestClient, session: AsyncSession
) -> list[tuple[str, str]]:
    """Return every event's type and the table of the record it is about, oldest first."""

    async def _select_event_types_and_tables() -> list[tuple[str, str]]:
        statement = select(col(DomainEvent.type), col(DomainEvent.aggregate_type)).order_by(
            col(DomainEvent.id)
        )
        return [(row[0], row[1]) for row in (await session.execute(statement)).all()]

    return run_on_app_event_loop(client, _select_event_types_and_tables)


def _fetch_sign_in_and_correspondence_email(
    client: TestClient, session: AsyncSession, practitioner: Practitioner
) -> dict[str, str | None]:
    """Read the PA's sign-in email from their user and the correspondence email from their practitioner record again from the database."""

    async def _select_both_emails() -> dict[str, str | None]:
        session.expunge_all()
        user = await session.get_one(User, practitioner.user_id)
        record = await session.get_one(Practitioner, practitioner.id)
        return {'sign_in_email': user.email, 'correspondence_email': record.correspondence_email}

    return run_on_app_event_loop(client, _select_both_emails)


def _fetch_sign_in_email_audit_entries(
    client: TestClient, session: AsyncSession, practitioner: Practitioner
) -> list[tuple[dict | None, dict | None]]:
    """Return the (before, after) values of each audit entry for a change of the PA's sign-in email."""

    async def _select_audit_entries() -> list[tuple[dict | None, dict | None]]:
        statement = select(col(AuditLogEntry.before), col(AuditLogEntry.after)).where(
            col(AuditLogEntry.action) == 'user.email_changed',
            col(AuditLogEntry.entity_id) == practitioner.user_id,
        )
        return [(row[0], row[1]) for row in (await session.execute(statement)).all()]

    return run_on_app_event_loop(client, _select_audit_entries)


def _set_the_time_the_routes_read(monkeypatch: pytest.MonkeyPatch, now: datetime) -> None:
    """Make the email-change routes read ``now`` as the current time."""
    monkeypatch.setattr(email_change_routes, 'utc_now', lambda: now)


def test_asking_to_change_email_returns_202_with_the_new_address_trimmed_and_lowercased(
    client, pa_auth_header, pa
):
    email, _ = pa

    response = client.post(
        _EMAIL_CHANGE_ENDPOINT,
        json={'email': ' Jordan.New@Example.com '},
        headers=pa_auth_header(email),
    )

    request = response.json()['data']
    del request['requested_at']  # The time of the request.
    assert (response.status_code, request) == (202, {'new_email': 'jordan.new@example.com'})


def test_asking_to_change_email_stores_an_open_request_with_no_code(
    client, pa_auth_header, route_db_session, pa
):
    """The request gets its code when the Worker emails it, not when the PA asks."""
    email, practitioner = pa

    client.post(_EMAIL_CHANGE_ENDPOINT, json={'email': _NEW_EMAIL}, headers=pa_auth_header(email))

    (request,) = _fetch_email_change_requests(client, route_db_session, practitioner.user_id)
    assert _pick_request_outcome_fields(request) == {
        'new_email': _NEW_EMAIL,
        'code_hash': None,
        'code_expires_at': None,
        'failed_attempts': 0,
        'confirmed_at': None,
        'cancelled_at': None,
    }


def test_asking_to_change_email_emits_email_change_requested_about_the_request(
    client, pa_auth_header, route_db_session, pa
):
    email, _ = pa

    client.post(_EMAIL_CHANGE_ENDPOINT, json={'email': _NEW_EMAIL}, headers=pa_auth_header(email))

    assert _fetch_event_types_and_tables(client, route_db_session) == [
        (EventType.PRACTITIONER_EMAIL_CHANGE_REQUESTED.value, 'email_change_requests')
    ]


def test_asking_for_an_address_another_account_has_returns_the_same_202_as_for_a_free_address(
    client, pa_auth_header, route_db_session, pa
):
    """The answer must not tell the caller whether the address has an account."""
    email, _ = pa
    run_on_app_event_loop(client, lambda: make_user(route_db_session, email=_NEW_EMAIL))

    response = client.post(
        _EMAIL_CHANGE_ENDPOINT, json={'email': _NEW_EMAIL}, headers=pa_auth_header(email)
    )

    request = response.json()['data']
    del request['requested_at']  # The time of the request.
    assert (response.status_code, request) == (202, {'new_email': _NEW_EMAIL})


def test_asking_for_the_email_the_pa_already_has_returns_422(client, pa_auth_header, pa):
    email, _ = pa

    response = client.post(
        _EMAIL_CHANGE_ENDPOINT, json={'email': email}, headers=pa_auth_header(email)
    )

    assert (response.status_code, response.json()) == (
        422,
        {'code': 'VALIDATION_ERROR', 'details': ['This is already your email']},
    )


def test_asking_for_the_sign_in_email_when_the_correspondence_email_differs_returns_202(
    client, pa_auth_header, route_db_session
):
    """A PA whose correspondence email differs from their sign-in email can make the sign-in email both."""
    sign_in_email, _ = _insert_pa_with_correspondence_email(
        client, route_db_session, 'other@example.com'
    )

    response = client.post(
        _EMAIL_CHANGE_ENDPOINT,
        json={'email': sign_in_email},
        headers=pa_auth_header(sign_in_email),
    )

    request = response.json()['data']
    del request['requested_at']  # The time of the request.
    assert (response.status_code, request) == (202, {'new_email': sign_in_email})


def test_asking_for_the_correspondence_email_when_the_sign_in_email_differs_returns_202(
    client, pa_auth_header, route_db_session
):
    """A PA whose correspondence email differs from their sign-in email can make the correspondence email both."""
    sign_in_email, _ = _insert_pa_with_correspondence_email(
        client, route_db_session, 'other@example.com'
    )

    response = client.post(
        _EMAIL_CHANGE_ENDPOINT,
        json={'email': 'other@example.com'},
        headers=pa_auth_header(sign_in_email),
    )

    request = response.json()['data']
    del request['requested_at']  # The time of the request.
    assert (response.status_code, request) == (202, {'new_email': 'other@example.com'})


def test_the_database_refuses_a_second_open_request_for_one_user(client, route_db_session, pa):
    _, practitioner = pa
    _insert_email_change_request(client, route_db_session, practitioner)

    async def _insert_a_second_open_request() -> None:
        await assert_database_rejects(
            route_db_session,
            'INSERT INTO email_change_requests (user_id, new_email, created_by, updated_by) '
            'VALUES (:user_id, :email, :user_id, :user_id)',
            {'user_id': practitioner.user_id, 'email': 'second@example.com'},
        )

    run_on_app_event_loop(client, _insert_a_second_open_request)


@pytest.mark.parametrize(
    'not_an_email',
    ['not-an-email', 'two@at@example.com', ''],
    ids=['no_at_sign', 'two_at_signs', 'empty'],
)
def test_asking_for_something_that_is_not_an_email_returns_422(
    client, pa_auth_header, pa, not_an_email
):
    sign_in_email, _ = pa

    response = client.post(
        _EMAIL_CHANGE_ENDPOINT, json={'email': not_an_email}, headers=pa_auth_header(sign_in_email)
    )

    assert (response.status_code, response.json()) == (
        422,
        {
            'code': 'VALIDATION_ERROR',
            'details': ["body.email: String should match pattern '^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$'"],
        },
    )


def test_a_second_request_cancels_the_first_and_leaves_only_itself_open(
    client, pa_auth_header, route_db_session, pa
):
    email, practitioner = pa
    headers = pa_auth_header(email)

    client.post(_EMAIL_CHANGE_ENDPOINT, json={'email': 'first@example.com'}, headers=headers)
    client.post(_EMAIL_CHANGE_ENDPOINT, json={'email': 'second@example.com'}, headers=headers)

    requests = _fetch_email_change_requests(client, route_db_session, practitioner.user_id)
    assert [
        (request.new_email, request.cancelled_at is not None, request.is_open)
        for request in requests
    ] == [('first@example.com', True, False), ('second@example.com', False, True)]


def test_a_sixth_request_within_an_hour_returns_429(client, pa_auth_header, pa):
    email, _ = pa
    headers = pa_auth_header(email)
    for number in range(1, 6):
        response = client.post(
            _EMAIL_CHANGE_ENDPOINT, json={'email': f'try{number}@example.com'}, headers=headers
        )
        assert response.status_code == 202

    response = client.post(
        _EMAIL_CHANGE_ENDPOINT, json={'email': 'try6@example.com'}, headers=headers
    )

    assert (response.status_code, response.json()) == (
        429,
        {'code': 'RATE_LIMITED', 'details': ['Try again in an hour']},
    )


def test_a_request_after_five_made_more_than_an_hour_ago_returns_202(
    client, pa_auth_header, route_db_session, pa
):
    email, practitioner = pa
    an_hour_and_a_minute_ago = datetime.now(timezone.utc) - timedelta(minutes=61)
    for _ in range(5):
        _insert_email_change_request(
            client,
            route_db_session,
            practitioner,
            created_at=an_hour_and_a_minute_ago,
            cancelled_at=an_hour_and_a_minute_ago,
        )

    response = client.post(
        _EMAIL_CHANGE_ENDPOINT, json={'email': _NEW_EMAIL}, headers=pa_auth_header(email)
    )

    assert response.status_code == 202


def test_confirming_with_no_request_waiting_returns_404(client, pa_auth_header, pa):
    email, _ = pa

    response = client.post(
        _CONFIRM_EMAIL_CHANGE_ENDPOINT,
        json={'code': _CONFIRMATION_CODE},
        headers=pa_auth_header(email),
    )

    assert (response.status_code, response.json()) == (
        404,
        {'code': 'NOT_FOUND', 'details': ['Ask for a new code']},
    )


def test_confirming_with_the_right_code_changes_the_sign_in_and_correspondence_email(
    client, pa_auth_header, route_db_session, pa, monkeypatch
):
    email, practitioner = pa
    _insert_email_change_request(client, route_db_session, practitioner)
    _set_the_time_the_routes_read(monkeypatch, _CODE_SENT_AT + timedelta(minutes=5))

    response = client.post(
        _CONFIRM_EMAIL_CHANGE_ENDPOINT,
        json={'code': _CONFIRMATION_CODE},
        headers=pa_auth_header(email),
    )

    # The response is the PA's whole profile, which the profile routes' tests compare whole.
    assert (response.status_code, response.json()['data']['email']) == (200, _NEW_EMAIL)
    assert _fetch_sign_in_and_correspondence_email(client, route_db_session, practitioner) == {
        'sign_in_email': _NEW_EMAIL,
        'correspondence_email': _NEW_EMAIL,
    }


def test_confirming_with_the_right_code_marks_the_request_confirmed_at_the_time_of_the_call(
    client, pa_auth_header, route_db_session, pa, monkeypatch
):
    email, practitioner = pa
    sent_request = _insert_email_change_request(client, route_db_session, practitioner)
    expected_after_confirming = _pick_request_outcome_fields(sent_request) | {
        'confirmed_at': _CODE_SENT_AT + timedelta(minutes=5)
    }
    _set_the_time_the_routes_read(monkeypatch, _CODE_SENT_AT + timedelta(minutes=5))

    client.post(
        _CONFIRM_EMAIL_CHANGE_ENDPOINT,
        json={'code': _CONFIRMATION_CODE},
        headers=pa_auth_header(email),
    )

    (request,) = _fetch_email_change_requests(client, route_db_session, practitioner.user_id)
    assert _pick_request_outcome_fields(request) == expected_after_confirming


def test_confirming_a_new_sign_in_email_changes_it_in_cognito_for_the_pas_account_id(
    client, pa_auth_header, route_db_session, pa, pa_identity, monkeypatch
):
    email, practitioner = pa
    _insert_email_change_request(client, route_db_session, practitioner)
    _set_the_time_the_routes_read(monkeypatch, _CODE_SENT_AT + timedelta(minutes=5))

    client.post(
        _CONFIRM_EMAIL_CHANGE_ENDPOINT,
        json={'code': _CONFIRMATION_CODE},
        headers=pa_auth_header(email),
    )

    async def _fetch_account_id() -> str:
        user = await route_db_session.get_one(User, practitioner.user_id)
        return str(user.public_id)

    assert pa_identity.email_changes == [
        (run_on_app_event_loop(client, _fetch_account_id), _NEW_EMAIL)
    ]


def test_confirming_an_address_cognito_refuses_returns_409_and_changes_no_email(
    client, pa_auth_header, route_db_session, pa, pa_identity, monkeypatch
):
    email, practitioner = pa
    _insert_email_change_request(client, route_db_session, practitioner)
    _set_the_time_the_routes_read(monkeypatch, _CODE_SENT_AT + timedelta(minutes=5))
    pa_identity.address_in_use = True

    response = client.post(
        _CONFIRM_EMAIL_CHANGE_ENDPOINT,
        json={'code': _CONFIRMATION_CODE},
        headers=pa_auth_header(email),
    )

    assert (response.status_code, response.json()) == (
        409,
        {'code': 'USER_EXISTS', 'details': ['Another account uses this email']},
    )
    assert _fetch_sign_in_and_correspondence_email(client, route_db_session, practitioner) == {
        'sign_in_email': email,
        'correspondence_email': None,
    }
    (request,) = _fetch_email_change_requests(client, route_db_session, practitioner.user_id)
    assert request.is_open


def test_confirming_writes_a_practitioner_history_row_with_the_new_correspondence_email(
    client, pa_auth_header, route_db_session, pa, monkeypatch
):
    email, practitioner = pa
    _insert_email_change_request(client, route_db_session, practitioner)
    _set_the_time_the_routes_read(monkeypatch, _CODE_SENT_AT + timedelta(minutes=5))

    client.post(
        _CONFIRM_EMAIL_CHANGE_ENDPOINT,
        json={'code': _CONFIRMATION_CODE},
        headers=pa_auth_header(email),
    )

    async def _fetch_fields_updated_in_practitioner_history() -> list[dict | None]:
        history = await route_db_session.scalars(
            select(PractitionerHistory.updated).where(
                col(PractitionerHistory.entity_id) == practitioner.id
            )
        )
        return list(history.all())

    # ``contact_entered_by`` is the user who last entered the PA's contact details: here, the PA.
    assert run_on_app_event_loop(client, _fetch_fields_updated_in_practitioner_history) == [
        {'correspondence_email': _NEW_EMAIL, 'contact_entered_by': practitioner.user_id}
    ]


def test_confirming_a_new_sign_in_email_writes_an_audit_entry_with_the_old_and_new_email(
    client, pa_auth_header, route_db_session, pa, monkeypatch
):
    email, practitioner = pa
    _insert_email_change_request(client, route_db_session, practitioner)
    _set_the_time_the_routes_read(monkeypatch, _CODE_SENT_AT + timedelta(minutes=5))

    client.post(
        _CONFIRM_EMAIL_CHANGE_ENDPOINT,
        json={'code': _CONFIRMATION_CODE},
        headers=pa_auth_header(email),
    )

    assert _fetch_sign_in_email_audit_entries(client, route_db_session, practitioner) == [
        ({'email': email}, {'email': _NEW_EMAIL})
    ]


def test_confirming_a_new_sign_in_email_emits_profile_changed_then_email_changed(
    client, pa_auth_header, route_db_session, pa, monkeypatch
):
    email, practitioner = pa
    _insert_email_change_request(client, route_db_session, practitioner)
    _set_the_time_the_routes_read(monkeypatch, _CODE_SENT_AT + timedelta(minutes=5))

    client.post(
        _CONFIRM_EMAIL_CHANGE_ENDPOINT,
        json={'code': _CONFIRMATION_CODE},
        headers=pa_auth_header(email),
    )

    assert _fetch_event_types_and_tables(client, route_db_session) == [
        (EventType.PRACTITIONER_PROFILE_CHANGED.value, 'practitioners'),
        (EventType.PRACTITIONER_EMAIL_CHANGED.value, 'email_change_requests'),
    ]


def test_confirming_the_sign_in_email_makes_it_the_correspondence_email_and_keeps_the_sign_in(
    client, pa_auth_header, route_db_session, monkeypatch
):
    email, practitioner = _insert_pa_with_correspondence_email(
        client, route_db_session, 'other@example.com'
    )
    _insert_email_change_request(client, route_db_session, practitioner, new_email=email)
    _set_the_time_the_routes_read(monkeypatch, _CODE_SENT_AT + timedelta(minutes=5))

    response = client.post(
        _CONFIRM_EMAIL_CHANGE_ENDPOINT,
        json={'code': _CONFIRMATION_CODE},
        headers=pa_auth_header(email),
    )

    assert response.status_code == 200
    assert _fetch_sign_in_and_correspondence_email(client, route_db_session, practitioner) == {
        'sign_in_email': email,
        'correspondence_email': email,
    }


def test_confirming_the_sign_in_email_makes_no_cognito_call(
    client, pa_auth_header, route_db_session, pa_identity, monkeypatch
):
    email, practitioner = _insert_pa_with_correspondence_email(
        client, route_db_session, 'other@example.com'
    )
    _insert_email_change_request(client, route_db_session, practitioner, new_email=email)
    _set_the_time_the_routes_read(monkeypatch, _CODE_SENT_AT + timedelta(minutes=5))

    client.post(
        _CONFIRM_EMAIL_CHANGE_ENDPOINT,
        json={'code': _CONFIRMATION_CODE},
        headers=pa_auth_header(email),
    )

    assert pa_identity.email_changes == []


def test_confirming_the_sign_in_email_writes_no_audit_entry_for_a_sign_in_change(
    client, pa_auth_header, route_db_session, monkeypatch
):
    email, practitioner = _insert_pa_with_correspondence_email(
        client, route_db_session, 'other@example.com'
    )
    _insert_email_change_request(client, route_db_session, practitioner, new_email=email)
    _set_the_time_the_routes_read(monkeypatch, _CODE_SENT_AT + timedelta(minutes=5))

    client.post(
        _CONFIRM_EMAIL_CHANGE_ENDPOINT,
        json={'code': _CONFIRMATION_CODE},
        headers=pa_auth_header(email),
    )

    assert _fetch_sign_in_email_audit_entries(client, route_db_session, practitioner) == []


def test_confirming_the_sign_in_email_emits_profile_changed_and_not_email_changed(
    client, pa_auth_header, route_db_session, monkeypatch
):
    email, practitioner = _insert_pa_with_correspondence_email(
        client, route_db_session, 'other@example.com'
    )
    _insert_email_change_request(client, route_db_session, practitioner, new_email=email)
    _set_the_time_the_routes_read(monkeypatch, _CODE_SENT_AT + timedelta(minutes=5))

    client.post(
        _CONFIRM_EMAIL_CHANGE_ENDPOINT,
        json={'code': _CONFIRMATION_CODE},
        headers=pa_auth_header(email),
    )

    assert _fetch_event_types_and_tables(client, route_db_session) == [
        (EventType.PRACTITIONER_PROFILE_CHANGED.value, 'practitioners')
    ]


def test_confirming_14_minutes_59_seconds_after_the_code_was_sent_returns_200(
    client, pa_auth_header, route_db_session, pa, monkeypatch
):
    email, practitioner = pa
    _insert_email_change_request(client, route_db_session, practitioner)
    _set_the_time_the_routes_read(monkeypatch, _CODE_SENT_AT + timedelta(minutes=14, seconds=59))

    response = client.post(
        _CONFIRM_EMAIL_CHANGE_ENDPOINT,
        json={'code': _CONFIRMATION_CODE},
        headers=pa_auth_header(email),
    )

    assert response.status_code == 200


def test_confirming_15_minutes_after_the_code_was_sent_returns_422_code_invalid(
    client, pa_auth_header, route_db_session, pa, monkeypatch
):
    email, practitioner = pa
    _insert_email_change_request(client, route_db_session, practitioner)
    _set_the_time_the_routes_read(monkeypatch, _CODE_SENT_AT + timedelta(minutes=15))

    response = client.post(
        _CONFIRM_EMAIL_CHANGE_ENDPOINT,
        json={'code': _CONFIRMATION_CODE},
        headers=pa_auth_header(email),
    )

    assert (response.status_code, response.json()) == (422, _CODE_INVALID_RESPONSE)


def test_confirming_with_a_wrong_code_returns_422_code_invalid_and_counts_one_failed_attempt(
    client, pa_auth_header, route_db_session, pa, monkeypatch
):
    email, practitioner = pa
    sent_request = _insert_email_change_request(client, route_db_session, practitioner)
    expected_after_one_wrong_code = _pick_request_outcome_fields(sent_request) | {
        'failed_attempts': 1
    }
    _set_the_time_the_routes_read(monkeypatch, _CODE_SENT_AT)

    response = client.post(
        _CONFIRM_EMAIL_CHANGE_ENDPOINT,
        json={'code': _WRONG_CONFIRMATION_CODE},
        headers=pa_auth_header(email),
    )

    assert (response.status_code, response.json()) == (422, _CODE_INVALID_RESPONSE)
    (request,) = _fetch_email_change_requests(client, route_db_session, practitioner.user_id)
    assert _pick_request_outcome_fields(request) == expected_after_one_wrong_code


def test_confirming_before_a_code_was_sent_returns_422_code_invalid_and_counts_one_failed_attempt(
    client, pa_auth_header, route_db_session, pa, monkeypatch
):
    """A request has no code until the Worker emails one, and never gets one when another account has the address."""
    email, practitioner = pa
    _insert_email_change_request(
        client, route_db_session, practitioner, code_hash=None, code_expires_at=None
    )
    _set_the_time_the_routes_read(monkeypatch, _CODE_SENT_AT)

    response = client.post(
        _CONFIRM_EMAIL_CHANGE_ENDPOINT,
        json={'code': _CONFIRMATION_CODE},
        headers=pa_auth_header(email),
    )

    assert (response.status_code, response.json()) == (422, _CODE_INVALID_RESPONSE)
    (request,) = _fetch_email_change_requests(client, route_db_session, practitioner.user_id)
    assert _pick_request_outcome_fields(request) == {
        'new_email': _NEW_EMAIL,
        'code_hash': None,
        'code_expires_at': None,
        'failed_attempts': 1,
        'confirmed_at': None,
        'cancelled_at': None,
    }


def _request_email_change_and_run_the_handler_that_sends_the_code(
    client: TestClient,
    session: AsyncSession,
    pa_identity: RecordingPaIdentity,
    headers: dict,
    practitioner: Practitioner,
) -> None:
    """Ask to change the PA's email to ``_NEW_EMAIL`` through the route, then run the Worker's handler that emails the code."""
    response = client.post(_EMAIL_CHANGE_ENDPOINT, json={'email': _NEW_EMAIL}, headers=headers)
    assert response.status_code == 202, response.json()
    (request,) = _fetch_email_change_requests(client, session, practitioner.user_id)
    (send_email_change_code,) = build_account_email_handlers(pa_identity)
    run_on_app_event_loop(
        client,
        lambda: run_handler(
            session,
            send_email_change_code,
            EventType.PRACTITIONER_EMAIL_CHANGE_REQUESTED,
            request,
        ),
    )


def test_a_wrong_code_for_an_address_no_other_account_has_returns_422_code_invalid(
    client, pa_auth_header, route_db_session, pa, pa_identity, monkeypatch
):
    email, practitioner = pa
    monkeypatch.setattr(email_change, 'generate_confirmation_code', lambda: _CONFIRMATION_CODE)
    headers = pa_auth_header(email)
    _request_email_change_and_run_the_handler_that_sends_the_code(
        client, route_db_session, pa_identity, headers, practitioner
    )

    response = client.post(
        _CONFIRM_EMAIL_CHANGE_ENDPOINT, json={'code': _WRONG_CONFIRMATION_CODE}, headers=headers
    )

    assert (response.status_code, response.json()) == (422, _CODE_INVALID_RESPONSE)


def test_a_wrong_code_for_an_address_another_account_has_returns_the_same_422_code_invalid(
    client, pa_auth_header, route_db_session, pa, pa_identity, monkeypatch
):
    """The answer must not tell the caller whether the address has an account."""
    email, practitioner = pa
    run_on_app_event_loop(client, lambda: make_user(route_db_session, email=_NEW_EMAIL))
    monkeypatch.setattr(email_change, 'generate_confirmation_code', lambda: _CONFIRMATION_CODE)
    headers = pa_auth_header(email)
    _request_email_change_and_run_the_handler_that_sends_the_code(
        client, route_db_session, pa_identity, headers, practitioner
    )

    response = client.post(
        _CONFIRM_EMAIL_CHANGE_ENDPOINT, json={'code': _WRONG_CONFIRMATION_CODE}, headers=headers
    )

    assert (response.status_code, response.json()) == (422, _CODE_INVALID_RESPONSE)


def test_the_fifth_wrong_code_cancels_the_request_so_even_the_right_code_then_returns_404(
    client, pa_auth_header, route_db_session, pa, monkeypatch
):
    email, practitioner = pa
    sent_request = _insert_email_change_request(
        client, route_db_session, practitioner, failed_attempts=4
    )
    expected_after_the_fifth_wrong_code = _pick_request_outcome_fields(sent_request) | {
        'failed_attempts': 5,
        'cancelled_at': _CODE_SENT_AT,
    }
    _set_the_time_the_routes_read(monkeypatch, _CODE_SENT_AT)
    headers = pa_auth_header(email)

    fifth_wrong_code = client.post(
        _CONFIRM_EMAIL_CHANGE_ENDPOINT, json={'code': _WRONG_CONFIRMATION_CODE}, headers=headers
    )
    right_code = client.post(
        _CONFIRM_EMAIL_CHANGE_ENDPOINT, json={'code': _CONFIRMATION_CODE}, headers=headers
    )

    assert (fifth_wrong_code.status_code, fifth_wrong_code.json()) == (422, _CODE_INVALID_RESPONSE)
    assert (right_code.status_code, right_code.json()) == (
        404,
        {'code': 'NOT_FOUND', 'details': ['Ask for a new code']},
    )
    (request,) = _fetch_email_change_requests(client, route_db_session, practitioner.user_id)
    assert _pick_request_outcome_fields(request) == expected_after_the_fifth_wrong_code


def test_confirming_an_address_another_account_took_since_the_request_returns_409(
    client, pa_auth_header, route_db_session, pa, monkeypatch
):
    email, practitioner = pa
    _insert_email_change_request(client, route_db_session, practitioner)
    run_on_app_event_loop(client, lambda: make_user(route_db_session, email=_NEW_EMAIL))
    _set_the_time_the_routes_read(monkeypatch, _CODE_SENT_AT)

    response = client.post(
        _CONFIRM_EMAIL_CHANGE_ENDPOINT,
        json={'code': _CONFIRMATION_CODE},
        headers=pa_auth_header(email),
    )

    assert (response.status_code, response.json()) == (
        409,
        {'code': 'USER_EXISTS', 'details': ['Another account uses this email']},
    )


@pytest.mark.parametrize(
    'not_six_digits', ['12345', '1234567', 'abcdef'], ids=['five_digits', 'seven_digits', 'letters']
)
def test_confirming_with_something_that_is_not_six_digits_returns_422(
    client, pa_auth_header, pa, not_six_digits
):
    email, _ = pa

    response = client.post(
        _CONFIRM_EMAIL_CHANGE_ENDPOINT, json={'code': not_six_digits}, headers=pa_auth_header(email)
    )

    assert (response.status_code, response.json()) == (
        422,
        {
            'code': 'VALIDATION_ERROR',
            'details': ["body.code: String should match pattern '^\\d{6}$'"],
        },
    )
