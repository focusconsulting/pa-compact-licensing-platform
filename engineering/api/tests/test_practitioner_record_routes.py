"""A state's staff read the record of a PA their state has a relationship with."""

from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime
from typing import Any
from uuid import uuid4

import pytest
from sqlmodel import col, select

from licensing_api.context import ChangeContext
from licensing_api.repo import history
from licensing_api.repo.application_transition import move_application_to_status
from licensing_api.repo.audit_log import AuditLogEntry
from licensing_api.repo.base import utc_now
from licensing_api.repo.document import Document, build_storage_key
from licensing_api.repo.domain_event import EventType, emit_event
from licensing_api.repo.eligibility_decision import (
    PROFILE_FIELD_GROUPS,
    EligibilityDecision,
    record_eligibility_decision,
)
from licensing_api.repo.eligibility_withdrawal import withdraw_eligibility
from licensing_api.repo.history import ParticipationApplicationHistory
from licensing_api.repo.notification import Notification, NotificationStatus, queue_notification
from licensing_api.repo.participation_application import (
    ApplicationStatus,
    ParticipationApplication,
)
from licensing_api.repo.practitioner import Practitioner
from licensing_api.repo.user import User
from tests.factories import (
    get_system_user_id,
    make_application,
    make_practitioner,
    make_qualifying_license,
    make_submitted_request,
    make_user,
)

_RECEIVED_AT = datetime(2026, 10, 14, 17, tzinfo=UTC)
_BACKGROUND_CHECK_COMPLETED_ON = date(2026, 10, 12)
_NO_SUCH_PA = {'code': 'NOT_FOUND', 'details': ['No such PA with a record in this state']}
_JORDAN_ALEX_SAMPLE_PROFILE: dict[str, Any] = {
    'legal_first_name': 'Jordan',
    'legal_middle_name': 'Alex',
    'legal_last_name': 'Sample',
    'date_of_birth': date(1988, 3, 14),
    'correspondence_email': 'jordan@sample-pa.example',
    'residence_line1': '100 Sample Street',
    'residence_city': 'Sample City',
    'residence_region': 'KS',
    'residence_postal_code': '66002',
    'nccpa_certification_number': '1234567',
    'pa_program_name': 'Sample University PA program',
    'pa_program_graduation_year': 2015,
}
_JORDAN_S_PERSONAL_INFORMATION = {
    'legal_name': 'Jordan Alex Sample',
    'date_of_birth': '1988-03-14',
    'correspondence_email': 'jordan@sample-pa.example',
    'phone': None,
    'residence_line1': '100 Sample Street',
    'residence_line2': None,
    'residence_city': 'Sample City',
    'residence_region': 'KS',
    'residence_postal_code': '66002',
    'other_names': [],
    'npi': None,
    'nccpa_certification_number': '1234567',
    'nccpa_certification_status': None,
    'nccpa_certification_expires_on': None,
    'pa_program_name': 'Sample University PA program',
    'pa_program_graduation_year': 2015,
    'verified': {},
}


def _run_on_app_event_loop[T](client, coroutine_function: Callable[[], Awaitable[T]]) -> T:
    """Run ``coroutine_function`` on the app's event loop, where ``route_db_session`` lives."""
    return client.portal.call(coroutine_function)


def _to_json_time(instant: datetime) -> str:
    return instant.isoformat().replace('+00:00', 'Z')


def _make_staff(client, session, state_code: str, grants: list[str], given_name: str) -> User:
    """Insert a state staff user named ``given_name`` Sample who holds ``grants`` in their state."""
    return _run_on_app_event_loop(
        client,
        lambda: make_user(
            session,
            role='state_staff',
            state_code=state_code,
            permissions={state_code: grants},
            given_name=given_name,
            family_name='Sample',
        ),
    )


@pytest.fixture
def taylor(client, route_db_session) -> User:
    """Taylor Sample, Kansas staff who may read private fields and record decisions."""
    return _make_staff(client, route_db_session, 'KS', ['read_private', 'write'], 'Taylor')


def _make_jordan_with_submitted_application(
    client, session
) -> tuple[Practitioner, ParticipationApplication]:
    """Insert Jordan Alex Sample, and submit their application to Kansas as Jordan, so its history starts with the submission."""

    async def _insert_and_submit() -> tuple[Practitioner, ParticipationApplication]:
        practitioner = await make_practitioner(session, **_JORDAN_ALEX_SAMPLE_PROFILE)
        draft = await make_application(
            session,
            practitioner,
            sql_state_code='KS',
            claimed_license_number='PA-000123',
            claimed_license_expires_on=date(2027, 6, 30),
        )
        await move_application_to_status(
            session,
            ChangeContext(practitioner.user_id, 'req-record-test'),
            draft,
            ApplicationStatus.SUBMITTED,
            EventType.APPLICATION_SUBMITTED,
            opened_at=_RECEIVED_AT,
            sworn_name='Jordan Alex Sample',
            sworn_at=_RECEIVED_AT,
        )
        return practitioner, draft

    return _run_on_app_event_loop(client, _insert_and_submit)


def _decide_as(
    client,
    session,
    staff: User,
    application: ParticipationApplication,
    *,
    is_eligible: bool,
    documents: tuple[Document, ...] = (),
) -> None:
    """Record ``staff``'s decision: eligible, with Kansas's record of license PA-000123, or not eligible because the NCCPA certification lapsed."""

    async def _record() -> None:
        if is_eligible:
            practitioner = await session.get_one(Practitioner, application.practitioner_id)
            await make_qualifying_license(
                session,
                practitioner,
                practitioner_id=None,
                state_code='KS',
                license_number='PA-000123',
                expires_on=date(2027, 6, 30),
            )
        await record_eligibility_decision(
            session,
            ChangeContext(staff.id, 'req-record-test'),
            application,
            EligibilityDecision(
                is_eligible=is_eligible,
                background_check_completed_on=_BACKGROUND_CHECK_COMPLETED_ON,
                denial_reason_code=None if is_eligible else 'nccpa_not_current',
                documents=documents,
            ),
        )

    _run_on_app_event_loop(client, _record)


def _email_the_pa_about(
    client,
    session,
    practitioner: Practitioner,
    application: ParticipationApplication,
    *,
    sent: bool,
) -> str | None:
    """Queue an email to the PA for a new event about ``application``, mark it sent when ``sent``, and return when it was sent."""

    async def _queue() -> str | None:
        ctx = ChangeContext(await get_system_user_id(session), 'req-record-test')
        event = await emit_event(session, ctx, EventType.APPLICATION_ELIGIBLE, application)
        await queue_notification(
            session,
            ctx,
            template='application_eligible',
            recipient_email='jordan@sample-pa.example',
            recipient_user_id=practitioner.user_id,
            context={},
            idempotency_key=f'{event.event_id}:application_eligible:jordan@sample-pa.example',
        )
        if not sent:
            return None
        email = (await session.scalars(select(Notification))).all()[-1]
        email.status = NotificationStatus.SENT
        email.sent_at = utc_now()
        await session.flush()
        return _to_json_time(email.sent_at)

    return _run_on_app_event_loop(client, _queue)


def _read_record(client, auth_header, staff: User, practitioner: Practitioner, state_code='KS'):
    return client.get(
        f'/api/states/{state_code}/practitioners/{practitioner.public_id}',
        headers=auth_header(staff.email),
    )


def _fetch_times_of_status_changes(
    client, session, application: ParticipationApplication
) -> list[str]:
    """Return when each change of the application's status was recorded, oldest first. The history shows these times."""

    async def _fetch() -> list[str]:
        statement = (
            select(ParticipationApplicationHistory)
            .where(col(ParticipationApplicationHistory.entity_id) == application.id)
            .order_by(col(ParticipationApplicationHistory.id))
        )
        return [_to_json_time(row.took_effect_at) for row in await session.scalars(statement)]

    return _run_on_app_event_loop(client, _fetch)


def _refresh_from_database[T](client, session, record: T) -> T:
    _run_on_app_event_loop(client, lambda: session.refresh(record))
    return record


def test_the_record_of_a_pa_found_eligible_returns_the_decision_and_a_history_newest_first(
    client, auth_header, route_db_session, taylor
):
    practitioner, application = _make_jordan_with_submitted_application(client, route_db_session)
    _decide_as(client, route_db_session, taylor, application, is_eligible=True)
    emailed_at = _email_the_pa_about(client, route_db_session, practitioner, application, sent=True)
    _refresh_from_database(client, route_db_session, application)
    decided_at = _to_json_time(application.decided_at)
    # The factory records no one as having entered the PA's fields.
    kansas_stamp = {
        'state_code': 'KS',
        'verified_at': decided_at,
        'entered_by': None,
        'changed_at': {},
    }
    submission_recorded_at, decision_recorded_at = _fetch_times_of_status_changes(
        client, route_db_session, application
    )

    response = _read_record(client, auth_header, taylor, practitioner)

    assert response.status_code == 200, response.text
    assert response.json() == {
        'data': {
            'id': str(practitioner.public_id),
            'name': 'Jordan Sample',
            'state_of_qualifying_license': 'KS',
            'application': {
                'id': str(application.public_id),
                'state_code': 'KS',
                'status': 'eligible',
                'opened_at': '2026-10-14T17:00:00Z',
                'decided_at': decided_at,
                'decided_by': 'Taylor Sample',
                'withdrawn_at': None,
                'withdrawn_by_state': False,
                'eligibility_withdrawn_at': None,
                'eligibility_withdrawal_reason': None,
                'may_withdraw_eligibility': True,
                'background_check_completed_on': '2026-10-12',
                'license_number': 'PA-000123',
                'license_expires_on': '2027-06-30',
                'denial_reason': None,
                'statements': [],
                'sworn_name': 'Jordan Alex Sample',
                'sworn_at': '2026-10-14T17:00:00Z',
                'documents': [],
            },
            'personal': {
                **_JORDAN_S_PERSONAL_INFORMATION,
                'verified': dict.fromkeys(PROFILE_FIELD_GROUPS, kansas_stamp),
            },
            'history': [
                {'at': emailed_at, 'what': 'email_sent', 'by': 'PA Compact'},
                {'at': decision_recorded_at, 'what': 'decided_eligible', 'by': 'Taylor Sample'},
                {
                    'at': decision_recorded_at,
                    'what': 'background_check_recorded',
                    'by': 'Taylor Sample',
                },
                {
                    'at': decision_recorded_at,
                    'what': 'requirements_and_license_checked',
                    'by': 'Taylor Sample',
                },
                {
                    'at': submission_recorded_at,
                    'what': 'application_submitted',
                    'by': 'Jordan Sample',
                },
            ],
        }
    }


def test_the_record_of_a_pa_found_not_eligible_returns_the_reason_and_no_license(
    client, auth_header, route_db_session, taylor
):
    practitioner, application = _make_jordan_with_submitted_application(client, route_db_session)
    _decide_as(client, route_db_session, taylor, application, is_eligible=False)

    record = _read_record(client, auth_header, taylor, practitioner).json()['data']

    assert (
        record['state_of_qualifying_license'],
        record['application']['status'],
        record['application']['denial_reason'],
        record['application']['license_number'],
        [row['what'] for row in record['history']],
    ) == (
        None,
        'denied',
        'Does not hold current NCCPA certification',
        None,
        [
            'decided_not_eligible',
            'background_check_recorded',
            'requirements_and_license_checked',
            'application_submitted',
        ],
    )


def test_a_pa_s_history_tells_a_reply_to_a_request_from_the_first_submission_and_shows_a_withdrawal(
    client, auth_header, route_db_session, taylor
):
    practitioner, application = _make_jordan_with_submitted_application(client, route_db_session)

    async def _ask_reply_and_withdraw() -> None:
        as_taylor = ChangeContext(taylor.id, 'req-record-test')
        as_jordan = ChangeContext(practitioner.user_id, 'req-record-test')
        await move_application_to_status(
            route_db_session,
            as_taylor,
            application,
            ApplicationStatus.INFO_REQUESTED,
            EventType.APPLICATION_INFO_REQUESTED,
            request_note='Please send your transcript.',
        )
        await move_application_to_status(
            route_db_session,
            as_jordan,
            application,
            ApplicationStatus.SUBMITTED,
            EventType.APPLICATION_RESUBMITTED,
        )
        await move_application_to_status(
            route_db_session,
            as_jordan,
            application,
            ApplicationStatus.WITHDRAWN,
            EventType.APPLICATION_WITHDRAWN,
            withdrawn_at=utc_now(),
        )

    _run_on_app_event_loop(client, _ask_reply_and_withdraw)

    record = _read_record(client, auth_header, taylor, practitioner).json()['data']

    assert [(row['what'], row['by']) for row in record['history']] == [
        ('application_withdrawn', 'Jordan Sample'),
        ('application_resubmitted', 'Jordan Sample'),
        ('information_requested', 'Taylor Sample'),
        ('application_submitted', 'Jordan Sample'),
    ]
    assert (record['application']['withdrawn_at'], record['application']['withdrawn_by_state']) == (
        _to_json_time(application.withdrawn_at),
        False,
    )


def test_the_record_of_a_pa_whose_application_the_state_withdrew_says_it_was_incomplete(
    client, auth_header, route_db_session, taylor
):
    practitioner, application = _make_jordan_with_submitted_application(client, route_db_session)

    async def _ask_then_withdraw_as_taylor() -> None:
        as_taylor = ChangeContext(taylor.id, 'req-record-test')
        await move_application_to_status(
            route_db_session,
            as_taylor,
            application,
            ApplicationStatus.INFO_REQUESTED,
            EventType.APPLICATION_INFO_REQUESTED,
            request_note='Please send your transcript.',
        )
        await move_application_to_status(
            route_db_session,
            as_taylor,
            application,
            ApplicationStatus.WITHDRAWN,
            EventType.APPLICATION_WITHDRAWN,
            withdrawn_at=utc_now(),
        )

    _run_on_app_event_loop(client, _ask_then_withdraw_as_taylor)

    record = _read_record(client, auth_header, taylor, practitioner).json()['data']

    assert (
        record['application']['status'],
        record['application']['withdrawn_at'],
        record['application']['withdrawn_by_state'],
        [(row['what'], row['by']) for row in record['history']],
    ) == (
        'withdrawn',
        _to_json_time(application.withdrawn_at),
        True,
        [
            ('application_withdrawn_as_incomplete', 'Taylor Sample'),
            ('information_requested', 'Taylor Sample'),
            ('application_submitted', 'Jordan Sample'),
        ],
    )


def test_a_pa_s_history_leaves_out_an_email_that_was_not_sent_and_one_about_another_application(
    client, auth_header, route_db_session, taylor
):
    practitioner, application = _make_jordan_with_submitted_application(client, route_db_session)
    _email_the_pa_about(client, route_db_session, practitioner, application, sent=False)
    earlier_application = _run_on_app_event_loop(
        client,
        lambda: make_application(
            route_db_session,
            practitioner,
            sql_state_code='KS',
            status=ApplicationStatus.WITHDRAWN,
            opened_at=datetime(2026, 1, 5, tzinfo=UTC),
            withdrawn_at=datetime(2026, 1, 9, tzinfo=UTC),
        ),
    )
    _email_the_pa_about(client, route_db_session, practitioner, earlier_application, sent=True)

    record = _read_record(client, auth_header, taylor, practitioner).json()['data']

    assert [row['what'] for row in record['history']] == ['application_submitted']


def _make_jordan_with_kansas_license(client, session, **overrides: Any) -> Practitioner:
    """Insert Jordan Alex Sample, with ``overrides`` replacing their profile's fields, holding a Kansas license and with no application."""

    async def _insert() -> Practitioner:
        practitioner = await make_practitioner(
            session, **{**_JORDAN_ALEX_SAMPLE_PROFILE, **overrides}
        )
        await make_qualifying_license(session, practitioner, state_code='KS')
        return practitioner

    return _run_on_app_event_loop(client, _insert)


def _change_profile_as(
    client, session, user_id: int, practitioner: Practitioner, **fields: Any
) -> str:
    """Set ``fields`` on the practitioner as ``user_id``, record the change in its history and an event, and return when it was recorded."""

    async def _change() -> str:
        before = history.snapshot_entity(practitioner)
        for field, value in fields.items():
            setattr(practitioner, field, value)
        ctx = ChangeContext(user_id, 'req-record-test')
        row = await history.write_history(session, ctx, practitioner, before=before)
        assert row is not None
        await emit_event(session, ctx, EventType.PRACTITIONER_PROFILE_CHANGED, practitioner)
        return _to_json_time(row.took_effect_at)

    return _run_on_app_event_loop(client, _change)


def _record_creation_in_history(client, session, practitioner: Practitioner) -> None:
    """Write the history row that records the practitioner's creation, which has no earlier values."""

    async def _record() -> None:
        ctx = ChangeContext(await get_system_user_id(session), 'req-record-test')
        await history.write_history(session, ctx, practitioner, before=None)
        await emit_event(session, ctx, EventType.PRACTITIONER_PROFILE_CHANGED, practitioner)

    _run_on_app_event_loop(client, _record)


def test_the_record_of_a_pa_who_holds_a_license_in_the_state_and_has_not_applied_has_no_application_and_no_history(
    client, auth_header, route_db_session, taylor
):
    practitioner = _make_jordan_with_kansas_license(client, route_db_session)
    _record_creation_in_history(client, route_db_session, practitioner)

    response = _read_record(client, auth_header, taylor, practitioner)

    assert response.status_code == 200, response.text
    assert response.json() == {
        'data': {
            'id': str(practitioner.public_id),
            'name': 'Jordan Sample',
            'state_of_qualifying_license': None,
            'application': None,
            'personal': _JORDAN_S_PERSONAL_INFORMATION,
            'history': [],
        }
    }


def _fetch_email_of_user(client, session, user_id: int) -> str:
    return _run_on_app_event_loop(client, lambda: session.get_one(User, user_id)).email


_KANSAS_VERIFIED_AT = datetime(2026, 6, 1, tzinfo=UTC)


def _move_kansas_verified_jordan_to_a_new_address(
    client, session, pa_auth_header, taylor
) -> Practitioner:
    """Jordan's address was entered by Taylor and verified by Kansas; Jordan changes it through their own profile."""
    practitioner = _make_jordan_with_kansas_license(
        client,
        session,
        residence_verified_by_state='KS',
        residence_verified_at=_KANSAS_VERIFIED_AT,
        residence_entered_by=taylor.id,
    )
    pa_email = _fetch_email_of_user(client, session, practitioner.user_id)
    changed = client.patch(
        '/api/me/profile',
        json={
            'residence': {
                'line1': '200 Sample Avenue',
                'city': 'Sample City',
                'region': 'KS',
                'postal_code': '66002',
                'country_code': 'US',
            }
        },
        headers=pa_auth_header(pa_email),
    )
    assert changed.status_code == 200, changed.text
    return practitioner


def test_a_verified_pa_s_address_change_is_in_the_history_as_made_by_the_pa(
    client, auth_header, pa_auth_header, route_db_session, taylor
):
    practitioner = _move_kansas_verified_jordan_to_a_new_address(
        client, route_db_session, pa_auth_header, taylor
    )

    record = _read_record(client, auth_header, taylor, practitioner).json()['data']

    assert [(row['what'], row['by']) for row in record['history']] == [
        ('address_changed', 'Jordan Sample')
    ]


def test_a_verified_pa_s_address_change_keeps_kansas_s_stamp_and_names_the_pa_as_who_entered_it(
    client, auth_header, pa_auth_header, route_db_session, taylor
):
    practitioner = _move_kansas_verified_jordan_to_a_new_address(
        client, route_db_session, pa_auth_header, taylor
    )

    record = _read_record(client, auth_header, taylor, practitioner).json()['data']

    assert record['personal']['verified'] == {
        'residence': {
            'state_code': 'KS',
            'verified_at': _to_json_time(_KANSAS_VERIFIED_AT),
            'entered_by': 'Jordan Sample',
            'changed_at': {'address': record['history'][0]['at']},
        }
    }


def _make_jordan_with_contact_details_kansas_verified(client, route_db_session):
    return _make_jordan_with_kansas_license(
        client,
        route_db_session,
        phone='7855550100',
        contact_verified_by_state='KS',
        contact_verified_at=datetime(2026, 6, 1, tzinfo=UTC),
    )


def test_a_phone_changed_after_kansas_verified_it_gives_a_time_of_change_for_the_phone_only(
    client, auth_header, route_db_session, taylor
):
    practitioner = _make_jordan_with_contact_details_kansas_verified(client, route_db_session)
    phone_changed_at = _change_profile_as(
        client, route_db_session, practitioner.user_id, practitioner, phone='7855550199'
    )

    record = _read_record(client, auth_header, taylor, practitioner).json()['data']

    assert record['personal']['verified']['contact']['changed_at'] == {'phone': phone_changed_at}


def test_a_phone_and_an_email_changed_after_kansas_verified_them_give_each_its_own_time_of_change(
    client, auth_header, route_db_session, taylor
):
    practitioner = _make_jordan_with_contact_details_kansas_verified(client, route_db_session)
    phone_changed_at = _change_profile_as(
        client, route_db_session, practitioner.user_id, practitioner, phone='7855550199'
    )
    email_changed_at = _change_profile_as(
        client,
        route_db_session,
        practitioner.user_id,
        practitioner,
        correspondence_email='jordan.new@sample-pa.example',
    )

    record = _read_record(client, auth_header, taylor, practitioner).json()['data']

    assert record['personal']['verified']['contact']['changed_at'] == {
        'phone': phone_changed_at,
        'email': email_changed_at,
    }


def test_a_phone_changed_twice_after_kansas_verified_it_gives_the_time_of_the_later_change(
    client, auth_header, route_db_session, taylor
):
    practitioner = _make_jordan_with_contact_details_kansas_verified(client, route_db_session)
    _change_profile_as(
        client, route_db_session, practitioner.user_id, practitioner, phone='7855550199'
    )
    second_change_at = _change_profile_as(
        client, route_db_session, practitioner.user_id, practitioner, phone='7855550188'
    )

    record = _read_record(client, auth_header, taylor, practitioner).json()['data']

    assert record['personal']['verified']['contact']['changed_at'] == {'phone': second_change_at}


def test_an_address_changed_before_kansas_verified_it_has_no_time_of_change(
    client, auth_header, route_db_session, taylor
):
    practitioner = _make_jordan_with_kansas_license(client, route_db_session)
    _change_profile_as(
        client, route_db_session, practitioner.user_id, practitioner, residence_line2='Unit 2'
    )
    _run_on_app_event_loop(
        client,
        lambda: _verify_groups(
            route_db_session, practitioner, utc_now(), residence=practitioner.user_id
        ),
    )

    record = _read_record(client, auth_header, taylor, practitioner).json()['data']

    assert record['personal']['verified']['residence']['changed_at'] == {}


_EMPTY_ADDRESS = {
    'residence_line1': None,
    'residence_city': None,
    'residence_region': None,
    'residence_postal_code': None,
}


@pytest.mark.parametrize(
    ('empty_fields', 'filled_in_fields'),
    [
        (_EMPTY_ADDRESS, {'residence_line1': '100 Sample Street', 'residence_city': 'Sample City'}),
        ({'phone': None}, {'phone': '7855550100'}),
    ],
    ids=['address', 'phone'],
)
def test_filling_in_an_empty_address_or_phone_is_not_in_the_history(
    client, auth_header, route_db_session, taylor, empty_fields, filled_in_fields
):
    practitioner = _make_jordan_with_kansas_license(client, route_db_session, **empty_fields)
    _change_profile_as(
        client, route_db_session, practitioner.user_id, practitioner, **filled_in_fields
    )

    record = _read_record(client, auth_header, taylor, practitioner).json()['data']

    assert record['history'] == []


def test_setting_a_first_correspondence_email_is_in_the_history(
    client, auth_header, route_db_session, taylor
):
    practitioner = _make_jordan_with_kansas_license(
        client, route_db_session, correspondence_email=None
    )
    changed_at = _change_profile_as(
        client,
        route_db_session,
        practitioner.user_id,
        practitioner,
        correspondence_email='jordan@sample-pa.example',
    )

    record = _read_record(client, auth_header, taylor, practitioner).json()['data']

    assert record['history'] == [{'at': changed_at, 'what': 'email_changed', 'by': 'Jordan Sample'}]


def test_a_new_phone_and_a_removed_address_line_are_each_in_the_history_newest_first(
    client, auth_header, route_db_session, taylor
):
    practitioner = _make_jordan_with_kansas_license(
        client, route_db_session, phone='7855550100', residence_line2='Apartment 4'
    )
    phone_changed_at = _change_profile_as(
        client, route_db_session, taylor.id, practitioner, phone='7855550199'
    )
    address_changed_at = _change_profile_as(
        client, route_db_session, practitioner.user_id, practitioner, residence_line2=None
    )

    record = _read_record(client, auth_header, taylor, practitioner).json()['data']

    assert record['history'] == [
        {'at': address_changed_at, 'what': 'address_changed', 'by': 'Jordan Sample'},
        {'at': phone_changed_at, 'what': 'phone_changed', 'by': 'Taylor Sample'},
    ]


def test_each_verified_group_shows_the_state_and_who_entered_it_and_an_unverified_group_is_left_out(
    client, auth_header, route_db_session, taylor
):
    verified_at = datetime(2026, 6, 1, tzinfo=UTC)
    system_id = _run_on_app_event_loop(client, lambda: get_system_user_id(route_db_session))
    practitioner = _make_jordan_with_kansas_license(client, route_db_session)
    _run_on_app_event_loop(
        client,
        lambda: _verify_groups(
            route_db_session,
            practitioner,
            verified_at,
            identity=practitioner.user_id,
            education=taylor.id,
            certification=system_id,
        ),
    )

    record = _read_record(client, auth_header, taylor, practitioner).json()['data']

    stamp = {'state_code': 'KS', 'verified_at': _to_json_time(verified_at), 'changed_at': {}}
    assert record['personal']['verified'] == {
        'identity': {**stamp, 'entered_by': 'Jordan Sample'},
        'education': {**stamp, 'entered_by': 'Taylor Sample'},
        'certification': {**stamp, 'entered_by': None},
    }


async def _verify_groups(
    session, practitioner: Practitioner, verified_at: datetime, **entered_by_group: int
) -> None:
    """Mark each group in ``entered_by_group`` verified by Kansas at ``verified_at``, as entered by the user given for it."""
    for group, user_id in entered_by_group.items():
        setattr(practitioner, f'{group}_entered_by', user_id)
        setattr(practitioner, f'{group}_verified_by_state', 'KS')
        setattr(practitioner, f'{group}_verified_at', verified_at)
    await session.flush()


def _upload_state_document(client, session, uploader: User) -> Document:
    """Insert a clean PDF that ``uploader`` uploaded for Kansas and has attached to nothing."""

    async def _insert_document() -> Document:
        document = Document(
            file_name='license-check.pdf',
            content_type='application/pdf',
            size_bytes=1,
            kind='proof',
            scan_status='clean',
            uploaded_in_state='KS',
            storage_key=build_storage_key(uuid4()),
            scanned_version_id='v1',
            created_by=uploader.id,
        )
        session.add(document)
        await session.flush()
        return document

    return _run_on_app_event_loop(client, _insert_document)


def test_the_state_that_decided_sees_the_document_it_attached_and_a_remote_state_does_not(
    client, auth_header, route_db_session, taylor
):
    practitioner, application = _make_jordan_with_submitted_application(client, route_db_session)
    document = _upload_state_document(client, route_db_session, taylor)
    _decide_as(
        client, route_db_session, taylor, application, is_eligible=True, documents=(document,)
    )
    # Jordan asks Oklahoma for a privilege, which lets Oklahoma's staff see Jordan's record.
    _run_on_app_event_loop(client, lambda: make_submitted_request(route_db_session, application))
    oklahoma_staff = _make_staff(client, route_db_session, 'OK', ['read_private'], 'Morgan')

    as_kansas = _read_record(client, auth_header, taylor, practitioner).json()['data']
    as_oklahoma = _read_record(
        client, auth_header, oklahoma_staff, practitioner, state_code='OK'
    ).json()['data']

    assert [d['id'] for d in as_kansas['application']['documents']] == [str(document.public_id)]
    assert as_oklahoma['application']['documents'] == []


def test_the_state_that_withdrew_eligibility_sees_its_reason_and_a_remote_state_does_not(
    client, auth_header, route_db_session, taylor
):
    practitioner, application = _make_jordan_with_submitted_application(client, route_db_session)
    _decide_as(client, route_db_session, taylor, application, is_eligible=True)
    # Jordan asks Oklahoma for a privilege, which lets Oklahoma's staff see Jordan's record.
    _run_on_app_event_loop(client, lambda: make_submitted_request(route_db_session, application))
    oklahoma_staff = _make_staff(client, route_db_session, 'OK', ['read_private'], 'Morgan')
    _run_on_app_event_loop(
        client,
        lambda: withdraw_eligibility(
            route_db_session,
            ChangeContext(taylor.id, 'req-record-test'),
            application,
            'The license was suspended.',
        ),
    )

    as_kansas = _read_record(client, auth_header, taylor, practitioner).json()['data']
    oklahoma_response = _read_record(
        client, auth_header, oklahoma_staff, practitioner, state_code='OK'
    )

    withdrawn_at = _to_json_time(application.eligibility_withdrawn_at)
    assert [
        (
            record['application']['status'],
            record['application']['eligibility_withdrawn_at'],
            record['application']['eligibility_withdrawal_reason'],
            record['history'][0]['what'],
        )
        for record in (as_kansas, oklahoma_response.json()['data'])
    ] == [
        (
            'eligibility_withdrawn',
            withdrawn_at,
            'The license was suspended.',
            'eligibility_withdrawn',
        ),
        ('eligibility_withdrawn', withdrawn_at, None, 'eligibility_withdrawn'),
    ]
    assert 'The license was suspended.' not in oklahoma_response.text


@pytest.mark.parametrize(
    ('reader_state', 'grants', 'is_eligible', 'may_withdraw_eligibility'),
    [
        pytest.param('KS', ['read_private', 'write'], True, True, id='deciding_state_with_write'),
        pytest.param('KS', ['read_private'], True, False, id='deciding_state_without_write'),
        pytest.param('KS', ['read_private', 'write'], False, False, id='pa_not_eligible'),
        pytest.param('OK', ['read_private', 'write'], True, False, id='remote_state_with_write'),
    ],
)
def test_a_pa_s_record_says_whether_the_reader_may_withdraw_eligibility(
    client,
    auth_header,
    route_db_session,
    taylor,
    reader_state,
    grants,
    is_eligible,
    may_withdraw_eligibility,
):
    practitioner, application = _make_jordan_with_submitted_application(client, route_db_session)
    _decide_as(client, route_db_session, taylor, application, is_eligible=is_eligible)
    if reader_state == 'OK':
        # A request to Oklahoma lets its staff see Jordan's record.
        _run_on_app_event_loop(
            client, lambda: make_submitted_request(route_db_session, application)
        )
    reader = _make_staff(client, route_db_session, reader_state, grants, 'Morgan')

    record = _read_record(
        client, auth_header, reader, practitioner, state_code=reader_state
    ).json()['data']

    assert record['application']['may_withdraw_eligibility'] is may_withdraw_eligibility


def test_reading_a_pa_s_record_writes_an_audit_entry_naming_the_reader(
    client, auth_header, route_db_session, taylor
):
    practitioner, _ = _make_jordan_with_submitted_application(client, route_db_session)

    response = _read_record(client, auth_header, taylor, practitioner)

    assert response.status_code == 200, response.text

    async def _fetch_entry() -> AuditLogEntry:
        statement = select(AuditLogEntry).where(col(AuditLogEntry.action) == 'practitioner.read')
        return (await route_db_session.scalars(statement)).one()

    entry = _run_on_app_event_loop(client, _fetch_entry)
    assert (entry.actor_user_id, entry.entity_type, entry.entity_id) == (
        taylor.id,
        'practitioners',
        practitioner.id,
    )


def test_reading_the_record_of_a_pa_with_no_tie_to_the_state_returns_404(
    client, auth_header, route_db_session, taylor
):
    # Jordan applied through Kansas only, so Oklahoma has no record of them.
    practitioner, _ = _make_jordan_with_submitted_application(client, route_db_session)
    oklahoma_staff = _make_staff(client, route_db_session, 'OK', ['read_private'], 'Morgan')

    response = _read_record(client, auth_header, oklahoma_staff, practitioner, state_code='OK')

    assert response.status_code == 404
    assert response.json() == _NO_SUCH_PA


def test_staff_without_the_read_private_permission_reading_a_pa_s_record_returns_403(
    client, auth_header, route_db_session
):
    practitioner, _ = _make_jordan_with_submitted_application(client, route_db_session)
    staff_with_write_only = _make_staff(client, route_db_session, 'KS', ['write'], 'Casey')

    response = _read_record(client, auth_header, staff_with_write_only, practitioner)

    assert response.status_code == 403
    assert response.json() == {
        'code': 'FORBIDDEN',
        'details': ['You need the read_private permission'],
    }
