"""A state's staff read the record of a PA their state has a relationship with."""

from datetime import UTC, date, datetime
from typing import Any

import pytest
from sqlmodel import col, select

from licensing_api.context import ChangeContext
from licensing_api.repo import history
from licensing_api.repo.application_transition import move_application_to_status
from licensing_api.repo.audit_log import AuditLogEntry
from licensing_api.repo.base import utc_now
from licensing_api.repo.document import Document
from licensing_api.repo.domain_event import EventType, emit_event
from licensing_api.repo.eligibility_decision import (
    EligibilityDecision,
    record_eligibility_decision,
)
from licensing_api.repo.eligibility_withdrawal import withdraw_eligibility
from licensing_api.repo.history import ParticipationApplicationHistory, PractitionerHistory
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
)
from tests.route_helpers import (
    format_time_as_json,
    make_state_staff_with_grants,
    refresh_from_database,
    run_on_app_event_loop,
)
from tests.state_staff_review_helpers import (
    EXPECTED_PERSONAL_INFORMATION,
    PA_PROFILE_FIELDS,
    build_expected_state_document,
    insert_unattached_state_document,
    make_kansas_license_on_record,
)

_RECEIVED_AT = datetime(2026, 10, 14, 17, tzinfo=UTC)
_BACKGROUND_CHECK_COMPLETED_ON = date(2026, 10, 12)
_KANSAS_VERIFIED_AT = datetime(2026, 6, 1, tzinfo=UTC)
_NO_SUCH_PA = {'code': 'NOT_FOUND', 'details': ['No such PA with a record in this state']}


@pytest.fixture
def ks_staff_who_may_review(client, route_db_session) -> User:
    """Return a Kansas staff user named Taylor Sample, who may read private fields and record decisions."""
    return make_state_staff_with_grants(
        client,
        route_db_session,
        'KS',
        ['read_private', 'write'],
        given_name='Taylor',
        family_name='Sample',
    )


def _make_pa_with_application_submitted_to_kansas(
    client, session
) -> tuple[Practitioner, ParticipationApplication]:
    """Insert a PA with ``PA_PROFILE_FIELDS``, named Jordan Alex Sample, and submit their application to Kansas as the PA.

    The application gives license PA-000123, expiring 2027-06-30. Kansas received it at
    ``_RECEIVED_AT``, and its history starts with the submission.
    """

    async def _insert_pa_and_submit_application() -> tuple[Practitioner, ParticipationApplication]:
        practitioner = await make_practitioner(session, **PA_PROFILE_FIELDS)
        draft = await make_application(
            session,
            practitioner,
            qualifying_license_state_code='KS',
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

    return run_on_app_event_loop(client, _insert_pa_and_submit_application)


def _record_eligibility_decision_as_staff(
    client,
    session,
    staff: User,
    application: ParticipationApplication,
    *,
    is_eligible: bool,
    documents: tuple[Document, ...] = (),
) -> None:
    """Record ``staff``'s decision on ``application``, with ``documents`` attached.

    The decision is eligible, or not eligible because the NCCPA certification is not current,
    with a background check completed on ``_BACKGROUND_CHECK_COMPLETED_ON``. An eligible decision
    needs the state's record of the license the application gives to be inserted first.
    """

    async def _record_decision_as_staff() -> None:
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

    run_on_app_event_loop(client, _record_decision_as_staff)
    refresh_from_database(client, session, application)


def _queue_eligibility_email_to_the_pa(
    client,
    session,
    practitioner: Practitioner,
    application: ParticipationApplication,
    *,
    sent: bool,
) -> str | None:
    """Emit an eligible event about ``application``, and queue the email it sends to the PA.

    Mark the email sent when ``sent``. Return when it was sent, or None when it was not.
    """

    async def _queue_eligibility_email() -> str | None:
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
        return format_time_as_json(email.sent_at)

    return run_on_app_event_loop(client, _queue_eligibility_email)


def _read_practitioner_record(
    client, auth_header, staff: User, practitioner: Practitioner, state_code: str
):
    """GET the PA's record from ``state_code``'s route as ``staff``, and return the response."""
    return client.get(
        f'/api/states/{state_code}/practitioners/{practitioner.public_id}',
        headers=auth_header(staff.email),
    )


def _fetch_times_of_status_changes(
    client, session, application: ParticipationApplication
) -> list[str]:
    """Return when each change of the application's status was recorded, oldest first. The record's history shows these times."""

    async def _select_status_change_times() -> list[str]:
        statement = (
            select(ParticipationApplicationHistory)
            .where(col(ParticipationApplicationHistory.entity_id) == application.id)
            .order_by(col(ParticipationApplicationHistory.id))
        )
        return [format_time_as_json(row.took_effect_at) for row in await session.scalars(statement)]

    return run_on_app_event_loop(client, _select_status_change_times)


def _build_expected_application(
    application: ParticipationApplication, **fields: Any
) -> dict[str, Any]:
    """Build the ``application`` block of the record, with ``fields`` replacing the values that differ.

    The application is one from ``_make_pa_with_application_submitted_to_kansas`` that the Kansas
    staff user Taylor Sample found eligible from Kansas's record of license PA-000123.
    """
    assert application.decided_at is not None
    return {
        'id': str(application.public_id),
        'state_code': 'KS',
        'status': 'eligible',
        'opened_at': format_time_as_json(_RECEIVED_AT),
        'decided_at': format_time_as_json(application.decided_at),
        'decided_by': 'Taylor Sample',
        'withdrawn_at': None,
        'withdrawn_by_state': False,
        'eligibility_withdrawn_at': None,
        'eligibility_withdrawal_reason': None,
        'may_withdraw_eligibility': True,
        'background_check_completed_on': _BACKGROUND_CHECK_COMPLETED_ON.isoformat(),
        'license_number': 'PA-000123',
        'license_expires_on': '2027-06-30',
        'denial_reason': None,
        'statements': [],
        'sworn_name': 'Jordan Alex Sample',
        'sworn_at': format_time_as_json(_RECEIVED_AT),
        'documents': [],
        **fields,
    }


def test_reading_the_record_of_a_pa_kansas_found_eligible_returns_the_whole_record(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, application = _make_pa_with_application_submitted_to_kansas(
        client, route_db_session
    )
    make_kansas_license_on_record(
        client,
        route_db_session,
        practitioner,
        'PA-000123',
        expires_on=date(2027, 6, 30),
        practitioner_id=None,
    )
    _record_eligibility_decision_as_staff(
        client, route_db_session, ks_staff_who_may_review, application, is_eligible=True
    )
    emailed_at = _queue_eligibility_email_to_the_pa(
        client, route_db_session, practitioner, application, sent=True
    )
    submission_recorded_at, decision_recorded_at = _fetch_times_of_status_changes(
        client, route_db_session, application
    )

    response = _read_practitioner_record(
        client, auth_header, ks_staff_who_may_review, practitioner, 'KS'
    )

    # The decision marked every group of profile fields verified by Kansas. The factory records
    # no one as having entered the PA's fields.
    expected_application = _build_expected_application(application)
    verified_by_kansas_at_the_decision = {
        'state_code': 'KS',
        'verified_at': expected_application['decided_at'],
        'entered_by': None,
        'changed_at': {},
    }
    assert response.status_code == 200, response.text
    assert response.json() == {
        'data': {
            'id': str(practitioner.public_id),
            'name': 'Jordan Sample',
            'state_of_qualifying_license': 'KS',
            'application': expected_application,
            'personal': {
                **EXPECTED_PERSONAL_INFORMATION,
                'verified': {
                    'identity': verified_by_kansas_at_the_decision,
                    'residence': verified_by_kansas_at_the_decision,
                    'contact': verified_by_kansas_at_the_decision,
                    'education': verified_by_kansas_at_the_decision,
                    'certification': verified_by_kansas_at_the_decision,
                },
            },
            'history': [
                {'happened_at': emailed_at, 'kind': 'email_sent', 'done_by': 'PA Compact'},
                {
                    'happened_at': decision_recorded_at,
                    'kind': 'decided_eligible',
                    'done_by': 'Taylor Sample',
                },
                {
                    'happened_at': decision_recorded_at,
                    'kind': 'background_check_recorded',
                    'done_by': 'Taylor Sample',
                },
                {
                    'happened_at': decision_recorded_at,
                    'kind': 'requirements_and_license_checked',
                    'done_by': 'Taylor Sample',
                },
                {
                    'happened_at': submission_recorded_at,
                    'kind': 'application_submitted',
                    'done_by': 'Jordan Sample',
                },
            ],
        }
    }


def test_reading_the_record_of_a_pa_kansas_found_not_eligible_returns_the_reason_and_no_license(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, application = _make_pa_with_application_submitted_to_kansas(
        client, route_db_session
    )
    _record_eligibility_decision_as_staff(
        client, route_db_session, ks_staff_who_may_review, application, is_eligible=False
    )
    submission_recorded_at, decision_recorded_at = _fetch_times_of_status_changes(
        client, route_db_session, application
    )

    response = _read_practitioner_record(
        client, auth_header, ks_staff_who_may_review, practitioner, 'KS'
    )

    assert response.status_code == 200, response.text
    assert response.json() == {
        'data': {
            'id': str(practitioner.public_id),
            'name': 'Jordan Sample',
            'state_of_qualifying_license': None,
            'application': _build_expected_application(
                application,
                status='denied',
                may_withdraw_eligibility=False,
                denial_reason='Does not hold current NCCPA certification',
                license_number=None,
                license_expires_on=None,
            ),
            'personal': EXPECTED_PERSONAL_INFORMATION,
            'history': [
                {
                    'happened_at': decision_recorded_at,
                    'kind': 'decided_not_eligible',
                    'done_by': 'Taylor Sample',
                },
                {
                    'happened_at': decision_recorded_at,
                    'kind': 'background_check_recorded',
                    'done_by': 'Taylor Sample',
                },
                {
                    'happened_at': decision_recorded_at,
                    'kind': 'requirements_and_license_checked',
                    'done_by': 'Taylor Sample',
                },
                {
                    'happened_at': submission_recorded_at,
                    'kind': 'application_submitted',
                    'done_by': 'Jordan Sample',
                },
            ],
        }
    }


def test_a_pas_history_lists_a_request_a_resubmission_and_a_withdrawal_newest_first(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, application = _make_pa_with_application_submitted_to_kansas(
        client, route_db_session
    )

    async def _ask_resubmit_and_withdraw() -> None:
        as_ks_staff = ChangeContext(ks_staff_who_may_review.id, 'req-record-test')
        as_the_pa = ChangeContext(practitioner.user_id, 'req-record-test')
        await move_application_to_status(
            route_db_session,
            as_ks_staff,
            application,
            ApplicationStatus.INFO_REQUESTED,
            EventType.APPLICATION_INFO_REQUESTED,
            request_note='Please send your transcript.',
        )
        await move_application_to_status(
            route_db_session,
            as_the_pa,
            application,
            ApplicationStatus.SUBMITTED,
            EventType.APPLICATION_RESUBMITTED,
        )
        await move_application_to_status(
            route_db_session,
            as_the_pa,
            application,
            ApplicationStatus.WITHDRAWN,
            EventType.APPLICATION_WITHDRAWN,
            withdrawn_at=utc_now(),
        )

    run_on_app_event_loop(client, _ask_resubmit_and_withdraw)
    submitted_at, asked_at, resubmitted_at, withdrawn_at = _fetch_times_of_status_changes(
        client, route_db_session, application
    )

    record = _read_practitioner_record(
        client, auth_header, ks_staff_who_may_review, practitioner, 'KS'
    ).json()['data']

    assert record['history'] == [
        {'happened_at': withdrawn_at, 'kind': 'application_withdrawn', 'done_by': 'Jordan Sample'},
        {
            'happened_at': resubmitted_at,
            'kind': 'application_resubmitted',
            'done_by': 'Jordan Sample',
        },
        {'happened_at': asked_at, 'kind': 'information_requested', 'done_by': 'Taylor Sample'},
        {'happened_at': submitted_at, 'kind': 'application_submitted', 'done_by': 'Jordan Sample'},
    ]
    assert (record['application']['withdrawn_at'], record['application']['withdrawn_by_state']) == (
        format_time_as_json(application.withdrawn_at),
        False,
    )


def test_the_record_of_a_pa_whose_application_the_state_withdrew_says_it_was_incomplete(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, application = _make_pa_with_application_submitted_to_kansas(
        client, route_db_session
    )

    async def _ask_then_withdraw_as_ks_staff() -> None:
        as_ks_staff = ChangeContext(ks_staff_who_may_review.id, 'req-record-test')
        await move_application_to_status(
            route_db_session,
            as_ks_staff,
            application,
            ApplicationStatus.INFO_REQUESTED,
            EventType.APPLICATION_INFO_REQUESTED,
            request_note='Please send your transcript.',
        )
        await move_application_to_status(
            route_db_session,
            as_ks_staff,
            application,
            ApplicationStatus.WITHDRAWN,
            EventType.APPLICATION_WITHDRAWN,
            withdrawn_at=utc_now(),
        )

    run_on_app_event_loop(client, _ask_then_withdraw_as_ks_staff)

    record = _read_practitioner_record(
        client, auth_header, ks_staff_who_may_review, practitioner, 'KS'
    ).json()['data']

    assert (
        record['application']['status'],
        record['application']['withdrawn_at'],
        record['application']['withdrawn_by_state'],
        [(row['kind'], row['done_by']) for row in record['history']],
    ) == (
        'withdrawn',
        format_time_as_json(application.withdrawn_at),
        True,
        [
            ('application_withdrawn_as_incomplete', 'Taylor Sample'),
            ('information_requested', 'Taylor Sample'),
            ('application_submitted', 'Jordan Sample'),
        ],
    )


def test_a_pas_history_leaves_out_an_email_that_was_not_sent(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, application = _make_pa_with_application_submitted_to_kansas(
        client, route_db_session
    )
    _queue_eligibility_email_to_the_pa(
        client, route_db_session, practitioner, application, sent=False
    )
    (submitted_at,) = _fetch_times_of_status_changes(client, route_db_session, application)

    record = _read_practitioner_record(
        client, auth_header, ks_staff_who_may_review, practitioner, 'KS'
    ).json()['data']

    assert record['history'] == [
        {'happened_at': submitted_at, 'kind': 'application_submitted', 'done_by': 'Jordan Sample'}
    ]


def test_a_pas_history_leaves_out_an_email_sent_about_an_earlier_application(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, application = _make_pa_with_application_submitted_to_kansas(
        client, route_db_session
    )
    earlier_application = run_on_app_event_loop(
        client,
        lambda: make_application(
            route_db_session,
            practitioner,
            qualifying_license_state_code='KS',
            status=ApplicationStatus.WITHDRAWN,
            opened_at=datetime(2026, 1, 5, tzinfo=UTC),
            withdrawn_at=datetime(2026, 1, 9, tzinfo=UTC),
        ),
    )
    _queue_eligibility_email_to_the_pa(
        client, route_db_session, practitioner, earlier_application, sent=True
    )
    (submitted_at,) = _fetch_times_of_status_changes(client, route_db_session, application)

    record = _read_practitioner_record(
        client, auth_header, ks_staff_who_may_review, practitioner, 'KS'
    ).json()['data']

    assert record['history'] == [
        {'happened_at': submitted_at, 'kind': 'application_submitted', 'done_by': 'Jordan Sample'}
    ]


def _make_pa_with_kansas_license(client, session, **overrides: Any) -> Practitioner:
    """Insert a PA with ``PA_PROFILE_FIELDS``, named Jordan Alex Sample, who holds a Kansas license and has no application.

    ``overrides`` replace the PA's profile fields.
    """

    async def _insert_pa_and_license() -> Practitioner:
        practitioner = await make_practitioner(session, **{**PA_PROFILE_FIELDS, **overrides})
        await make_qualifying_license(session, practitioner, state_code='KS')
        return practitioner

    return run_on_app_event_loop(client, _insert_pa_and_license)


def _change_profile_as_user(
    client, session, user_id: int, practitioner: Practitioner, **fields: Any
) -> str:
    """Set ``fields`` on the practitioner as ``user_id``, record the change in its history and an event, and return when it was recorded."""

    async def _set_fields_and_write_history() -> str:
        before = history.snapshot_entity(practitioner)
        for field, value in fields.items():
            setattr(practitioner, field, value)
        ctx = ChangeContext(user_id, 'req-record-test')
        row = await history.write_history(session, ctx, practitioner, before=before)
        assert row is not None
        await emit_event(session, ctx, EventType.PRACTITIONER_PROFILE_CHANGED, practitioner)
        return format_time_as_json(row.took_effect_at)

    return run_on_app_event_loop(client, _set_fields_and_write_history)


def _record_creation_in_history(client, session, practitioner: Practitioner) -> None:
    """Write the history row that records the practitioner's creation, which has no earlier values."""

    async def _write_creation_history_row() -> None:
        ctx = ChangeContext(await get_system_user_id(session), 'req-record-test')
        await history.write_history(session, ctx, practitioner, before=None)
        await emit_event(session, ctx, EventType.PRACTITIONER_PROFILE_CHANGED, practitioner)

    run_on_app_event_loop(client, _write_creation_history_row)


def test_the_record_of_a_pa_who_holds_a_license_in_the_state_and_has_not_applied_has_no_application_and_no_history(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner = _make_pa_with_kansas_license(client, route_db_session)
    _record_creation_in_history(client, route_db_session, practitioner)

    response = _read_practitioner_record(
        client, auth_header, ks_staff_who_may_review, practitioner, 'KS'
    )

    assert response.status_code == 200, response.text
    assert response.json() == {
        'data': {
            'id': str(practitioner.public_id),
            'name': 'Jordan Sample',
            # Holding a license does not set the state of qualifying license: only a state
            # finding the PA eligible does.
            'state_of_qualifying_license': None,
            'application': None,
            'personal': EXPECTED_PERSONAL_INFORMATION,
            'history': [],
        }
    }


def _fetch_email_of_user(client, session, user_id: int) -> str:
    """Return the sign-in email of the user with this ID."""
    return run_on_app_event_loop(client, lambda: session.get_one(User, user_id)).email


def _fetch_time_of_latest_profile_change(client, session, practitioner: Practitioner) -> str:
    """Return when the newest change to the practitioner's profile was recorded in its history."""

    async def _select_latest_practitioner_history_row() -> PractitionerHistory:
        statement = (
            select(PractitionerHistory)
            .where(col(PractitionerHistory.entity_id) == practitioner.id)
            .order_by(col(PractitionerHistory.id).desc())
            .limit(1)
        )
        return (await session.scalars(statement)).one()

    latest_change = run_on_app_event_loop(client, _select_latest_practitioner_history_row)
    return format_time_as_json(latest_change.took_effect_at)


def _change_address_kansas_verified_through_the_pas_profile(
    client, session, pa_auth_header, ks_staff: User
) -> Practitioner:
    """Insert a PA whose address ``ks_staff`` entered and Kansas verified at ``_KANSAS_VERIFIED_AT``, change the address through the PA's own profile, and return the PA."""
    practitioner = _make_pa_with_kansas_license(
        client,
        session,
        residence_verified_by_state='KS',
        residence_verified_at=_KANSAS_VERIFIED_AT,
        residence_entered_by=ks_staff.id,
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


def test_a_pa_changing_an_address_kansas_verified_is_in_the_history_as_made_by_the_pa(
    client, auth_header, pa_auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner = _change_address_kansas_verified_through_the_pas_profile(
        client, route_db_session, pa_auth_header, ks_staff_who_may_review
    )
    address_changed_at = _fetch_time_of_latest_profile_change(
        client, route_db_session, practitioner
    )

    record = _read_practitioner_record(
        client, auth_header, ks_staff_who_may_review, practitioner, 'KS'
    ).json()['data']

    assert record['history'] == [
        {'happened_at': address_changed_at, 'kind': 'address_changed', 'done_by': 'Jordan Sample'}
    ]


def test_a_pa_changing_an_address_kansas_verified_keeps_it_verified_and_names_the_pa_as_who_entered_it(
    client, auth_header, pa_auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner = _change_address_kansas_verified_through_the_pas_profile(
        client, route_db_session, pa_auth_header, ks_staff_who_may_review
    )
    address_changed_at = _fetch_time_of_latest_profile_change(
        client, route_db_session, practitioner
    )

    record = _read_practitioner_record(
        client, auth_header, ks_staff_who_may_review, practitioner, 'KS'
    ).json()['data']

    assert record['personal']['verified'] == {
        'residence': {
            'state_code': 'KS',
            'verified_at': format_time_as_json(_KANSAS_VERIFIED_AT),
            'entered_by': 'Jordan Sample',
            'changed_at': {'address': address_changed_at},
        }
    }


def _make_pa_whose_contact_details_kansas_verified(client, session) -> Practitioner:
    """Insert a PA with a Kansas license whose phone and correspondence email Kansas verified at ``_KANSAS_VERIFIED_AT``."""
    return _make_pa_with_kansas_license(
        client,
        session,
        phone='7855550100',
        contact_verified_by_state='KS',
        contact_verified_at=_KANSAS_VERIFIED_AT,
    )


def _build_expected_contact_verification(changed_at: dict[str, str]) -> dict[str, Any]:
    """Build the ``verified`` block of a PA from ``_make_pa_whose_contact_details_kansas_verified``, whose contact fields changed at the times in ``changed_at``."""
    return {
        'contact': {
            'state_code': 'KS',
            'verified_at': format_time_as_json(_KANSAS_VERIFIED_AT),
            'entered_by': None,
            'changed_at': changed_at,
        }
    }


def test_a_phone_changed_after_kansas_verified_it_gives_a_time_of_change_for_the_phone_only(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner = _make_pa_whose_contact_details_kansas_verified(client, route_db_session)
    phone_changed_at = _change_profile_as_user(
        client, route_db_session, practitioner.user_id, practitioner, phone='7855550199'
    )

    record = _read_practitioner_record(
        client, auth_header, ks_staff_who_may_review, practitioner, 'KS'
    ).json()['data']

    assert record['personal']['verified'] == _build_expected_contact_verification(
        {'phone': phone_changed_at}
    )


def test_a_phone_and_an_email_changed_after_kansas_verified_them_give_each_its_own_time_of_change(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner = _make_pa_whose_contact_details_kansas_verified(client, route_db_session)
    phone_changed_at = _change_profile_as_user(
        client, route_db_session, practitioner.user_id, practitioner, phone='7855550199'
    )
    email_changed_at = _change_profile_as_user(
        client,
        route_db_session,
        practitioner.user_id,
        practitioner,
        correspondence_email='jordan.new@sample-pa.example',
    )

    record = _read_practitioner_record(
        client, auth_header, ks_staff_who_may_review, practitioner, 'KS'
    ).json()['data']

    assert record['personal']['verified'] == _build_expected_contact_verification(
        {'phone': phone_changed_at, 'email': email_changed_at}
    )


def test_a_phone_changed_twice_after_kansas_verified_it_gives_the_time_of_the_later_change(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner = _make_pa_whose_contact_details_kansas_verified(client, route_db_session)
    _change_profile_as_user(
        client, route_db_session, practitioner.user_id, practitioner, phone='7855550199'
    )
    second_change_at = _change_profile_as_user(
        client, route_db_session, practitioner.user_id, practitioner, phone='7855550188'
    )

    record = _read_practitioner_record(
        client, auth_header, ks_staff_who_may_review, practitioner, 'KS'
    ).json()['data']

    assert record['personal']['verified'] == _build_expected_contact_verification(
        {'phone': second_change_at}
    )


def test_an_address_changed_before_kansas_verified_it_has_no_time_of_change(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner = _make_pa_with_kansas_license(client, route_db_session)
    _change_profile_as_user(
        client, route_db_session, practitioner.user_id, practitioner, residence_line2='Unit 2'
    )
    verified_at = utc_now()
    run_on_app_event_loop(
        client,
        lambda: _mark_groups_verified_by_kansas(
            route_db_session, practitioner, verified_at, residence=practitioner.user_id
        ),
    )

    record = _read_practitioner_record(
        client, auth_header, ks_staff_who_may_review, practitioner, 'KS'
    ).json()['data']

    assert record['personal']['verified'] == {
        'residence': {
            'state_code': 'KS',
            'verified_at': format_time_as_json(verified_at),
            'entered_by': 'Jordan Sample',
            'changed_at': {},
        }
    }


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
    client, auth_header, route_db_session, ks_staff_who_may_review, empty_fields, filled_in_fields
):
    practitioner = _make_pa_with_kansas_license(client, route_db_session, **empty_fields)
    _change_profile_as_user(
        client, route_db_session, practitioner.user_id, practitioner, **filled_in_fields
    )

    record = _read_practitioner_record(
        client, auth_header, ks_staff_who_may_review, practitioner, 'KS'
    ).json()['data']

    assert record['history'] == []


def test_setting_a_first_correspondence_email_is_in_the_history(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner = _make_pa_with_kansas_license(client, route_db_session, correspondence_email=None)
    changed_at = _change_profile_as_user(
        client,
        route_db_session,
        practitioner.user_id,
        practitioner,
        correspondence_email='jordan@sample-pa.example',
    )

    record = _read_practitioner_record(
        client, auth_header, ks_staff_who_may_review, practitioner, 'KS'
    ).json()['data']

    assert record['history'] == [
        {'happened_at': changed_at, 'kind': 'email_changed', 'done_by': 'Jordan Sample'}
    ]


def test_a_new_phone_and_a_removed_address_line_are_each_in_the_history_newest_first(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner = _make_pa_with_kansas_license(
        client, route_db_session, phone='7855550100', residence_line2='Apartment 4'
    )
    phone_changed_at = _change_profile_as_user(
        client, route_db_session, ks_staff_who_may_review.id, practitioner, phone='7855550199'
    )
    address_changed_at = _change_profile_as_user(
        client, route_db_session, practitioner.user_id, practitioner, residence_line2=None
    )

    record = _read_practitioner_record(
        client, auth_header, ks_staff_who_may_review, practitioner, 'KS'
    ).json()['data']

    assert record['history'] == [
        {'happened_at': address_changed_at, 'kind': 'address_changed', 'done_by': 'Jordan Sample'},
        {'happened_at': phone_changed_at, 'kind': 'phone_changed', 'done_by': 'Taylor Sample'},
    ]


async def _mark_groups_verified_by_kansas(
    session, practitioner: Practitioner, verified_at: datetime, **entered_by_group: int
) -> None:
    """Mark each group of profile fields in ``entered_by_group`` verified by Kansas at ``verified_at``, as entered by the user given for it."""
    for group, user_id in entered_by_group.items():
        setattr(practitioner, f'{group}_entered_by', user_id)
        setattr(practitioner, f'{group}_verified_by_state', 'KS')
        setattr(practitioner, f'{group}_verified_at', verified_at)
    await session.flush()


def test_each_verified_group_shows_the_state_and_who_entered_it_and_an_unverified_group_is_left_out(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    """A state verifies a PA's profile fields in groups: identity, residence, contact, education and certification."""
    verified_at = datetime(2026, 6, 1, tzinfo=UTC)
    system_id = run_on_app_event_loop(client, lambda: get_system_user_id(route_db_session))
    practitioner = _make_pa_with_kansas_license(client, route_db_session)
    run_on_app_event_loop(
        client,
        lambda: _mark_groups_verified_by_kansas(
            route_db_session,
            practitioner,
            verified_at,
            identity=practitioner.user_id,
            education=ks_staff_who_may_review.id,
            certification=system_id,
        ),
    )

    record = _read_practitioner_record(
        client, auth_header, ks_staff_who_may_review, practitioner, 'KS'
    ).json()['data']

    verified_by_kansas = {
        'state_code': 'KS',
        'verified_at': format_time_as_json(verified_at),
        'changed_at': {},
    }
    assert record['personal']['verified'] == {
        'identity': {**verified_by_kansas, 'entered_by': 'Jordan Sample'},
        'education': {**verified_by_kansas, 'entered_by': 'Taylor Sample'},
        # The system user is shown as no one.
        'certification': {**verified_by_kansas, 'entered_by': None},
    }


def test_a_document_attached_to_a_decision_is_on_the_record_for_the_deciding_state_and_not_for_a_state_the_pa_asked_for_a_privilege(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, application = _make_pa_with_application_submitted_to_kansas(
        client, route_db_session
    )
    make_kansas_license_on_record(
        client,
        route_db_session,
        practitioner,
        'PA-000123',
        expires_on=date(2027, 6, 30),
        practitioner_id=None,
    )
    document = insert_unattached_state_document(
        client, route_db_session, ks_staff_who_may_review.email, 'KS'
    )
    _record_eligibility_decision_as_staff(
        client,
        route_db_session,
        ks_staff_who_may_review,
        application,
        is_eligible=True,
        documents=(document,),
    )
    # The PA asks Oklahoma for a privilege, which lets Oklahoma's staff read the PA's record.
    run_on_app_event_loop(client, lambda: make_submitted_request(route_db_session, application))
    ok_state_staff = make_state_staff_with_grants(client, route_db_session, 'OK', ['read_private'])

    as_kansas = _read_practitioner_record(
        client, auth_header, ks_staff_who_may_review, practitioner, 'KS'
    ).json()['data']
    as_oklahoma = _read_practitioner_record(
        client, auth_header, ok_state_staff, practitioner, 'OK'
    ).json()['data']

    assert as_kansas['application'] == _build_expected_application(
        application, documents=[build_expected_state_document(document)]
    )
    assert as_oklahoma['application'] == _build_expected_application(
        application, documents=[], decided_by=None, may_withdraw_eligibility=False
    )


def _find_eligible_from_kansas_record_of_the_license(
    client, session, staff: User, practitioner: Practitioner, application: ParticipationApplication
) -> None:
    """Insert Kansas's record of license PA-000123 and record ``staff``'s decision that the PA is eligible."""
    make_kansas_license_on_record(
        client,
        session,
        practitioner,
        'PA-000123',
        expires_on=date(2027, 6, 30),
        practitioner_id=None,
    )
    _record_eligibility_decision_as_staff(client, session, staff, application, is_eligible=True)


def test_the_state_that_withdrew_eligibility_sees_its_reason_and_a_remote_state_does_not(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, application = _make_pa_with_application_submitted_to_kansas(
        client, route_db_session
    )
    _find_eligible_from_kansas_record_of_the_license(
        client, route_db_session, ks_staff_who_may_review, practitioner, application
    )
    # The PA asks Oklahoma for a privilege, which lets Oklahoma's staff read the PA's record.
    run_on_app_event_loop(client, lambda: make_submitted_request(route_db_session, application))
    ok_state_staff = make_state_staff_with_grants(client, route_db_session, 'OK', ['read_private'])
    run_on_app_event_loop(
        client,
        lambda: withdraw_eligibility(
            route_db_session,
            ChangeContext(ks_staff_who_may_review.id, 'req-record-test'),
            application,
            'The license was suspended.',
        ),
    )

    as_kansas = _read_practitioner_record(
        client, auth_header, ks_staff_who_may_review, practitioner, 'KS'
    ).json()['data']
    oklahoma_response = _read_practitioner_record(
        client, auth_header, ok_state_staff, practitioner, 'OK'
    )

    withdrawn_at = format_time_as_json(application.eligibility_withdrawn_at)
    assert [
        (
            record['application']['status'],
            record['application']['eligibility_withdrawn_at'],
            record['application']['eligibility_withdrawal_reason'],
            record['history'][0]['kind'],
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
    ks_staff_who_may_review,
    reader_state,
    grants,
    is_eligible,
    may_withdraw_eligibility,
):
    practitioner, application = _make_pa_with_application_submitted_to_kansas(
        client, route_db_session
    )
    if is_eligible:
        _find_eligible_from_kansas_record_of_the_license(
            client, route_db_session, ks_staff_who_may_review, practitioner, application
        )
    else:
        _record_eligibility_decision_as_staff(
            client, route_db_session, ks_staff_who_may_review, application, is_eligible=False
        )
    if reader_state == 'OK':
        # A request to Oklahoma lets its staff read the PA's record.
        run_on_app_event_loop(client, lambda: make_submitted_request(route_db_session, application))
    reader = make_state_staff_with_grants(client, route_db_session, reader_state, grants)

    record = _read_practitioner_record(
        client, auth_header, reader, practitioner, reader_state
    ).json()['data']

    assert record['application']['may_withdraw_eligibility'] is may_withdraw_eligibility


def test_a_state_the_pa_asked_for_a_privilege_reading_the_record_sees_kansas_staff_in_place_of_the_name_of_who_decided(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, application = _make_pa_with_application_submitted_to_kansas(
        client, route_db_session
    )
    make_kansas_license_on_record(
        client,
        route_db_session,
        practitioner,
        'PA-000123',
        expires_on=date(2027, 6, 30),
        practitioner_id=None,
    )
    _record_eligibility_decision_as_staff(
        client, route_db_session, ks_staff_who_may_review, application, is_eligible=True
    )
    emailed_at = _queue_eligibility_email_to_the_pa(
        client, route_db_session, practitioner, application, sent=True
    )
    submission_recorded_at, decision_recorded_at = _fetch_times_of_status_changes(
        client, route_db_session, application
    )
    # The PA asks Oklahoma for a privilege, which lets Oklahoma's staff read the PA's record.
    run_on_app_event_loop(client, lambda: make_submitted_request(route_db_session, application))
    ok_state_staff = make_state_staff_with_grants(client, route_db_session, 'OK', ['read_private'])

    response = _read_practitioner_record(client, auth_header, ok_state_staff, practitioner, 'OK')

    expected_application = _build_expected_application(
        application, decided_by=None, may_withdraw_eligibility=False
    )
    verified_by_kansas_at_the_decision = {
        'state_code': 'KS',
        'verified_at': expected_application['decided_at'],
        'entered_by': None,
        'changed_at': {},
    }
    assert response.status_code == 200, response.text
    assert response.json() == {
        'data': {
            'id': str(practitioner.public_id),
            'name': 'Jordan Sample',
            'state_of_qualifying_license': 'KS',
            'application': expected_application,
            'personal': {
                **EXPECTED_PERSONAL_INFORMATION,
                'verified': dict.fromkeys(
                    ('identity', 'residence', 'contact', 'education', 'certification'),
                    verified_by_kansas_at_the_decision,
                ),
            },
            'history': [
                {'happened_at': emailed_at, 'kind': 'email_sent', 'done_by': 'PA Compact'},
                {
                    'happened_at': decision_recorded_at,
                    'kind': 'decided_eligible',
                    'done_by': 'Kansas staff',
                },
                {
                    'happened_at': decision_recorded_at,
                    'kind': 'background_check_recorded',
                    'done_by': 'Kansas staff',
                },
                {
                    'happened_at': decision_recorded_at,
                    'kind': 'requirements_and_license_checked',
                    'done_by': 'Kansas staff',
                },
                {
                    'happened_at': submission_recorded_at,
                    'kind': 'application_submitted',
                    'done_by': 'Jordan Sample',
                },
            ],
        }
    }


def test_a_state_where_the_pa_only_holds_a_license_reading_the_record_sees_kansas_staff_in_place_of_the_name_of_who_decided(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, application = _make_pa_with_application_submitted_to_kansas(
        client, route_db_session
    )
    _record_eligibility_decision_as_staff(
        client, route_db_session, ks_staff_who_may_review, application, is_eligible=False
    )
    submission_recorded_at, decision_recorded_at = _fetch_times_of_status_changes(
        client, route_db_session, application
    )
    # The PA holds an Oklahoma license, which lets Oklahoma's staff read the PA's record.
    run_on_app_event_loop(
        client, lambda: make_qualifying_license(route_db_session, practitioner, state_code='OK')
    )
    ok_state_staff = make_state_staff_with_grants(client, route_db_session, 'OK', ['read_private'])

    response = _read_practitioner_record(client, auth_header, ok_state_staff, practitioner, 'OK')

    assert response.status_code == 200, response.text
    assert response.json() == {
        'data': {
            'id': str(practitioner.public_id),
            'name': 'Jordan Sample',
            'state_of_qualifying_license': None,
            'application': _build_expected_application(
                application,
                status='denied',
                decided_by=None,
                may_withdraw_eligibility=False,
                denial_reason='Does not hold current NCCPA certification',
                license_number=None,
                license_expires_on=None,
            ),
            'personal': EXPECTED_PERSONAL_INFORMATION,
            'history': [
                {
                    'happened_at': decision_recorded_at,
                    'kind': 'decided_not_eligible',
                    'done_by': 'Kansas staff',
                },
                {
                    'happened_at': decision_recorded_at,
                    'kind': 'background_check_recorded',
                    'done_by': 'Kansas staff',
                },
                {
                    'happened_at': decision_recorded_at,
                    'kind': 'requirements_and_license_checked',
                    'done_by': 'Kansas staff',
                },
                {
                    'happened_at': submission_recorded_at,
                    'kind': 'application_submitted',
                    'done_by': 'Jordan Sample',
                },
            ],
        }
    }


def test_reading_a_pas_record_writes_an_audit_entry_naming_the_reader(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, _ = _make_pa_with_application_submitted_to_kansas(client, route_db_session)

    response = _read_practitioner_record(
        client, auth_header, ks_staff_who_may_review, practitioner, 'KS'
    )

    assert response.status_code == 200, response.text

    async def _fetch_practitioner_read_audit_entry() -> AuditLogEntry:
        statement = select(AuditLogEntry).where(col(AuditLogEntry.action) == 'practitioner.read')
        return (await route_db_session.scalars(statement)).one()

    entry = run_on_app_event_loop(client, _fetch_practitioner_read_audit_entry)
    assert entry.model_dump(include={'actor_user_id', 'entity_type', 'entity_id'}) == {
        'actor_user_id': ks_staff_who_may_review.id,
        'entity_type': 'practitioners',
        'entity_id': practitioner.id,
    }


def test_reading_the_record_of_a_pa_who_has_only_applied_through_another_state_returns_404(
    client, auth_header, route_db_session
):
    # The PA applied through Kansas only, so Oklahoma has no record of them.
    practitioner, _ = _make_pa_with_application_submitted_to_kansas(client, route_db_session)
    ok_state_staff = make_state_staff_with_grants(client, route_db_session, 'OK', ['read_private'])

    response = _read_practitioner_record(client, auth_header, ok_state_staff, practitioner, 'OK')

    assert response.status_code == 404
    assert response.json() == _NO_SUCH_PA


def test_staff_without_the_read_private_permission_reading_a_pas_record_returns_403(
    client, auth_header, route_db_session
):
    practitioner, _ = _make_pa_with_application_submitted_to_kansas(client, route_db_session)
    ks_staff_with_write_only = make_state_staff_with_grants(
        client, route_db_session, 'KS', ['write']
    )

    response = _read_practitioner_record(
        client, auth_header, ks_staff_with_write_only, practitioner, 'KS'
    )

    assert response.status_code == 403
    assert response.json() == {
        'code': 'FORBIDDEN',
        'details': ['You need the read_private permission'],
    }
