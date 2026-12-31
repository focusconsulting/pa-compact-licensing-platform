"""A state's staff read the record of a PA their state has a relationship with."""

from datetime import UTC, date, datetime
from typing import Any

import pytest
from sqlmodel import col, select

from licensing_api.context import ChangeContext
from licensing_api.repo.application_transition import move_application_to_status
from licensing_api.repo.audit_log import AuditLogEntry
from licensing_api.repo.base import utc_now
from licensing_api.repo.document import Document
from licensing_api.repo.domain_event import EventType, emit_event
from licensing_api.repo.eligibility_decision import (
    EligibilityDecision,
    record_eligibility_decision,
)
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

    expected_application = _build_expected_application(application)
    assert response.status_code == 200, response.text
    assert response.json() == {
        'data': {
            'id': str(practitioner.public_id),
            'name': 'Jordan Sample',
            'state_of_qualifying_license': 'KS',
            'application': expected_application,
            'personal': EXPECTED_PERSONAL_INFORMATION,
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


def test_the_record_of_a_pa_who_holds_a_license_in_the_state_and_has_not_applied_has_no_application(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner = _make_pa_with_kansas_license(client, route_db_session)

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
        application, documents=[], decided_by=None
    )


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

    expected_application = _build_expected_application(application, decided_by=None)
    assert response.status_code == 200, response.text
    assert response.json() == {
        'data': {
            'id': str(practitioner.public_id),
            'name': 'Jordan Sample',
            'state_of_qualifying_license': 'KS',
            'application': expected_application,
            'personal': EXPECTED_PERSONAL_INFORMATION,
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
