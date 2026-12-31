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
)

# When Kansas received the application ``_make_jordan_with_submitted_application`` inserts.
_RECEIVED_AT = datetime(2026, 10, 14, 17, tzinfo=UTC)
_BACKGROUND_CHECK_COMPLETED_ON = date(2026, 10, 12)


@pytest.fixture
def kansas_staff_taylor(client, route_db_session) -> User:
    """Return Taylor Sample, a Kansas staff user who may read private fields and record decisions."""
    return make_state_staff_with_grants(
        client,
        route_db_session,
        'KS',
        ['read_private', 'write'],
        given_name='Taylor',
        family_name='Sample',
    )


def _make_oklahoma_staff_who_may_read_private_fields(client, session) -> User:
    """Insert an Oklahoma staff user who may read private fields, and return the user."""
    return make_state_staff_with_grants(client, session, 'OK', ['read_private'])


def _make_jordan_with_submitted_application(
    client, session
) -> tuple[Practitioner, ParticipationApplication]:
    """Insert the PA Jordan Alex Sample, with every field in ``PA_PROFILE_FIELDS``, and submit their application to Kansas as Jordan at ``_RECEIVED_AT``.

    The application gives license PA-000123, expiring 2027-06-30. Submitting it writes the first
    row of its history. Return the PA and the application.
    """

    async def _insert_and_submit() -> tuple[Practitioner, ParticipationApplication]:
        practitioner = await make_practitioner(session, **PA_PROFILE_FIELDS)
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

    return run_on_app_event_loop(client, _insert_and_submit)


def _record_decision_as_staff(
    client,
    session,
    staff: User,
    application: ParticipationApplication,
    *,
    is_eligible: bool,
    documents: tuple[Document, ...] = (),
) -> None:
    """Record ``staff``'s decision on ``application``, with a background check completed on ``_BACKGROUND_CHECK_COMPLETED_ON``.

    An eligible decision first inserts Kansas's record of license PA-000123, expiring
    2027-06-30, which the decision links to the PA. A not-eligible decision gives the reason
    ``nccpa_not_current``. ``documents`` are attached to the decision.
    """

    async def _insert_license_and_record_decision() -> None:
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

    run_on_app_event_loop(client, _insert_license_and_record_decision)


def _queue_email_to_the_pa_about_application(
    client,
    session,
    practitioner: Practitioner,
    application: ParticipationApplication,
    *,
    mark_as_sent: bool,
) -> str | None:
    """Queue an email to the PA for a new event about ``application``.

    With ``mark_as_sent``, mark the email sent and return when it was sent. Without, leave it
    queued and return None.
    """

    async def _queue_email() -> str | None:
        ctx = ChangeContext(await get_system_user_id(session), 'req-record-test')
        event = await emit_event(session, ctx, EventType.APPLICATION_ELIGIBLE, application)
        idempotency_key = f'{event.event_id}:application_eligible:jordan@sample-pa.example'
        await queue_notification(
            session,
            ctx,
            template='application_eligible',
            recipient_email='jordan@sample-pa.example',
            recipient_user_id=practitioner.user_id,
            context={},
            idempotency_key=idempotency_key,
        )
        if not mark_as_sent:
            return None
        statement = select(Notification).where(col(Notification.idempotency_key) == idempotency_key)
        email = (await session.scalars(statement)).one()
        email.status = NotificationStatus.SENT
        email.sent_at = utc_now()
        await session.flush()
        return format_time_as_json(email.sent_at)

    return run_on_app_event_loop(client, _queue_email)


def _get_practitioner_record(
    client, auth_header, staff: User, practitioner: Practitioner, state_code: str
):
    """GET ``practitioner``'s record in ``state_code`` as ``staff``, and return the response."""
    return client.get(
        f'/api/states/{state_code}/practitioners/{practitioner.public_id}',
        headers=auth_header(staff.email),
    )


def _fetch_times_of_status_changes(
    client, session, application: ParticipationApplication
) -> list[str]:
    """Return when each change of the application's status was recorded, oldest first. The PA's history shows these times."""

    async def _select_times_of_history_rows() -> list[str]:
        statement = (
            select(ParticipationApplicationHistory)
            .where(col(ParticipationApplicationHistory.entity_id) == application.id)
            .order_by(col(ParticipationApplicationHistory.id))
        )
        return [format_time_as_json(row.took_effect_at) for row in await session.scalars(statement)]

    return run_on_app_event_loop(client, _select_times_of_history_rows)


def _build_expected_application(
    application: ParticipationApplication, **fields: Any
) -> dict[str, Any]:
    """Build the ``application`` block of the record for an application from ``_make_jordan_with_submitted_application`` that Kansas has not decided, with ``fields`` replacing the values that differ."""
    return {
        'id': str(application.public_id),
        'state_code': 'KS',
        'status': 'submitted',
        'opened_at': format_time_as_json(_RECEIVED_AT),
        'decided_at': None,
        'decided_by': None,
        'background_check_completed_on': None,
        'license_number': None,
        'license_expires_on': None,
        'denial_reason': None,
        'statements': [],
        'sworn_name': 'Jordan Alex Sample',
        'sworn_at': format_time_as_json(_RECEIVED_AT),
        'documents': [],
        **fields,
    }


def test_reading_the_record_of_a_pa_found_eligible_returns_the_whole_record(
    client, auth_header, route_db_session, kansas_staff_taylor
):
    practitioner, application = _make_jordan_with_submitted_application(client, route_db_session)
    _record_decision_as_staff(
        client, route_db_session, kansas_staff_taylor, application, is_eligible=True
    )
    emailed_at = _queue_email_to_the_pa_about_application(
        client, route_db_session, practitioner, application, mark_as_sent=True
    )
    refresh_from_database(client, route_db_session, application)
    submission_recorded_at, decision_recorded_at = _fetch_times_of_status_changes(
        client, route_db_session, application
    )

    response = _get_practitioner_record(
        client, auth_header, kansas_staff_taylor, practitioner, 'KS'
    )

    assert response.status_code == 200, response.text
    assert response.json() == {
        'data': {
            'id': str(practitioner.public_id),
            'name': 'Jordan Sample',
            'state_of_qualifying_license': 'KS',
            'application': _build_expected_application(
                application,
                status='eligible',
                decided_at=format_time_as_json(application.decided_at),
                decided_by='Taylor Sample',
                background_check_completed_on='2026-10-12',
                license_number='PA-000123',
                license_expires_on='2027-06-30',
            ),
            'personal': EXPECTED_PERSONAL_INFORMATION,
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


def test_reading_the_record_of_a_pa_found_not_eligible_returns_the_reason_and_no_license(
    client, auth_header, route_db_session, kansas_staff_taylor
):
    practitioner, application = _make_jordan_with_submitted_application(client, route_db_session)
    _record_decision_as_staff(
        client, route_db_session, kansas_staff_taylor, application, is_eligible=False
    )
    refresh_from_database(client, route_db_session, application)
    submission_recorded_at, decision_recorded_at = _fetch_times_of_status_changes(
        client, route_db_session, application
    )

    response = _get_practitioner_record(
        client, auth_header, kansas_staff_taylor, practitioner, 'KS'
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
                decided_at=format_time_as_json(application.decided_at),
                decided_by='Taylor Sample',
                background_check_completed_on='2026-10-12',
                denial_reason='Does not hold current NCCPA certification',
            ),
            'personal': EXPECTED_PERSONAL_INFORMATION,
            'history': [
                {
                    'at': decision_recorded_at,
                    'what': 'decided_not_eligible',
                    'by': 'Taylor Sample',
                },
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


def test_a_pa_s_history_lists_a_request_for_information_the_pa_s_reply_and_a_withdrawal_newest_first(
    client, auth_header, route_db_session, kansas_staff_taylor
):
    """A submission that follows a request for information is shown as ``application_resubmitted``, and the first submission as ``application_submitted``."""
    practitioner, application = _make_jordan_with_submitted_application(client, route_db_session)

    async def _request_information_reply_and_withdraw() -> None:
        as_taylor = ChangeContext(kansas_staff_taylor.id, 'req-record-test')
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

    run_on_app_event_loop(client, _request_information_reply_and_withdraw)
    submitted_at, requested_at, replied_at, withdrawn_at = _fetch_times_of_status_changes(
        client, route_db_session, application
    )

    response = _get_practitioner_record(
        client, auth_header, kansas_staff_taylor, practitioner, 'KS'
    )

    assert response.status_code == 200, response.text
    assert response.json()['data']['history'] == [
        {'at': withdrawn_at, 'what': 'application_withdrawn', 'by': 'Jordan Sample'},
        {'at': replied_at, 'what': 'application_resubmitted', 'by': 'Jordan Sample'},
        {'at': requested_at, 'what': 'information_requested', 'by': 'Taylor Sample'},
        {'at': submitted_at, 'what': 'application_submitted', 'by': 'Jordan Sample'},
    ]


def test_a_pa_s_history_leaves_out_an_email_that_is_queued_and_not_sent(
    client, auth_header, route_db_session, kansas_staff_taylor
):
    practitioner, application = _make_jordan_with_submitted_application(client, route_db_session)
    _queue_email_to_the_pa_about_application(
        client, route_db_session, practitioner, application, mark_as_sent=False
    )
    (submission_recorded_at,) = _fetch_times_of_status_changes(
        client, route_db_session, application
    )

    response = _get_practitioner_record(
        client, auth_header, kansas_staff_taylor, practitioner, 'KS'
    )

    assert response.status_code == 200, response.text
    assert response.json()['data']['history'] == [
        {'at': submission_recorded_at, 'what': 'application_submitted', 'by': 'Jordan Sample'}
    ]


def test_a_pa_s_history_leaves_out_an_email_sent_about_an_earlier_application(
    client, auth_header, route_db_session, kansas_staff_taylor
):
    """The record shows the history of the PA's latest application only."""
    practitioner, application = _make_jordan_with_submitted_application(client, route_db_session)
    earlier_application = run_on_app_event_loop(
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
    _queue_email_to_the_pa_about_application(
        client, route_db_session, practitioner, earlier_application, mark_as_sent=True
    )
    (submission_recorded_at,) = _fetch_times_of_status_changes(
        client, route_db_session, application
    )

    response = _get_practitioner_record(
        client, auth_header, kansas_staff_taylor, practitioner, 'KS'
    )

    assert response.status_code == 200, response.text
    assert response.json()['data']['history'] == [
        {'at': submission_recorded_at, 'what': 'application_submitted', 'by': 'Jordan Sample'}
    ]


def test_reading_the_record_of_a_pa_who_holds_a_license_in_the_state_and_has_not_applied_returns_no_application(
    client, auth_header, route_db_session, kansas_staff_taylor
):
    async def _insert_pa_with_kansas_license() -> Practitioner:
        practitioner = await make_practitioner(route_db_session, **PA_PROFILE_FIELDS)
        await make_qualifying_license(route_db_session, practitioner, state_code='KS')
        return practitioner

    practitioner = run_on_app_event_loop(client, _insert_pa_with_kansas_license)

    response = _get_practitioner_record(
        client, auth_header, kansas_staff_taylor, practitioner, 'KS'
    )

    assert response.status_code == 200, response.text
    assert response.json() == {
        'data': {
            'id': str(practitioner.public_id),
            'name': 'Jordan Sample',
            'state_of_qualifying_license': None,
            'application': None,
            'personal': EXPECTED_PERSONAL_INFORMATION,
            'history': [],
        }
    }


def _find_jordan_eligible_with_a_document_attached(
    client, session, staff: User
) -> tuple[Practitioner, ParticipationApplication, Document]:
    """Insert Jordan's application to Kansas, and record on it, as ``staff``, an eligible decision with a document ``staff`` uploaded for Kansas.

    Return the PA, the application and the document.
    """
    practitioner, application = _make_jordan_with_submitted_application(client, session)
    document = insert_unattached_state_document(client, session, staff.email, 'KS')
    _record_decision_as_staff(
        client, session, staff, application, is_eligible=True, documents=(document,)
    )
    return practitioner, application, document


def test_reading_a_pa_s_record_returns_the_document_attached_to_the_decision_to_the_state_that_decided(
    client, auth_header, route_db_session, kansas_staff_taylor
):
    practitioner, _, document = _find_jordan_eligible_with_a_document_attached(
        client, route_db_session, kansas_staff_taylor
    )

    response = _get_practitioner_record(
        client, auth_header, kansas_staff_taylor, practitioner, 'KS'
    )

    assert response.status_code == 200, response.text
    assert response.json()['data']['application']['documents'] == [
        build_expected_state_document(document)
    ]


def test_reading_a_pa_s_record_returns_no_document_attached_to_the_decision_to_a_remote_state(
    client, auth_header, route_db_session, kansas_staff_taylor
):
    """A remote state is one the PA asked for a privilege in. The request lets its staff read the PA's record."""
    practitioner, application, _ = _find_jordan_eligible_with_a_document_attached(
        client, route_db_session, kansas_staff_taylor
    )
    # Jordan asks Oklahoma for a privilege.
    run_on_app_event_loop(
        client,
        lambda: make_submitted_request(route_db_session, application, remote_state_code='OK'),
    )
    oklahoma_staff = _make_oklahoma_staff_who_may_read_private_fields(client, route_db_session)

    response = _get_practitioner_record(client, auth_header, oklahoma_staff, practitioner, 'OK')

    assert response.status_code == 200, response.text
    assert response.json()['data']['application']['documents'] == []


def test_reading_a_pa_s_record_writes_an_audit_entry_naming_the_reader(
    client, auth_header, route_db_session, kansas_staff_taylor
):
    practitioner, _ = _make_jordan_with_submitted_application(client, route_db_session)

    response = _get_practitioner_record(
        client, auth_header, kansas_staff_taylor, practitioner, 'KS'
    )

    assert response.status_code == 200, response.text

    async def _fetch_practitioner_read_entry() -> AuditLogEntry:
        statement = select(AuditLogEntry).where(col(AuditLogEntry.action) == 'practitioner.read')
        return (await route_db_session.scalars(statement)).one()

    entry = run_on_app_event_loop(client, _fetch_practitioner_read_entry)
    assert entry.model_dump(include={'actor_user_id', 'entity_type', 'entity_id'}) == {
        'actor_user_id': kansas_staff_taylor.id,
        'entity_type': 'practitioners',
        'entity_id': practitioner.id,
    }


def test_reading_the_record_of_a_pa_with_no_tie_to_the_state_returns_404(
    client, auth_header, route_db_session
):
    # Jordan applied through Kansas only, so Oklahoma has no record of them.
    practitioner, _ = _make_jordan_with_submitted_application(client, route_db_session)
    oklahoma_staff = _make_oklahoma_staff_who_may_read_private_fields(client, route_db_session)

    response = _get_practitioner_record(client, auth_header, oklahoma_staff, practitioner, 'OK')

    assert response.status_code == 404
    assert response.json() == {
        'code': 'NOT_FOUND',
        'details': ['No such PA with a record in this state'],
    }


def test_staff_without_the_read_private_permission_reading_a_pa_s_record_returns_403(
    client, auth_header, route_db_session
):
    practitioner, _ = _make_jordan_with_submitted_application(client, route_db_session)
    kansas_staff_with_write_only = make_state_staff_with_grants(
        client, route_db_session, 'KS', ['write']
    )

    response = _get_practitioner_record(
        client, auth_header, kansas_staff_with_write_only, practitioner, 'KS'
    )

    assert response.status_code == 403
    assert response.json() == {
        'code': 'FORBIDDEN',
        'details': ['You need the read_private permission'],
    }
