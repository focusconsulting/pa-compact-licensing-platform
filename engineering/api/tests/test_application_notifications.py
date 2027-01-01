"""Practitioner and application events email the PA, the state, and the Commission.

A "remote state" is a state where the PA holds, or has asked for, a privilege to practice.
"""

from datetime import datetime, timezone

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.config import settings
from licensing_api.context import get_system_context
from licensing_api.events import HandlerRegistry
from licensing_api.notifications import applications
from licensing_api.repo.domain_event import DomainEvent, EventType, emit_event
from licensing_api.repo.notification import Notification
from licensing_api.repo.participation_application import ApplicationStatus, ParticipationApplication
from licensing_api.repo.practitioner import Practitioner
from licensing_api.repo.privilege import AdministratorStatus, DeactivationReason
from licensing_api.repo.user import User
from tests.factories import (
    make_application,
    make_eligible_application,
    make_practitioner,
    make_privilege,
    make_submitted_request,
    make_user,
)
from tests.notification_helpers import OPS_TEST_EMAIL, generate_test_contacts, run_handler


@pytest.fixture(autouse=True)
def _set_commission_ops_email(monkeypatch):
    """Configure ``OPS_TEST_EMAIL`` as the address that gets the Commission's copies."""
    monkeypatch.setattr(settings, 'commission_ops_email', OPS_TEST_EMAIL)


@pytest.fixture
async def state_contacts(db_session):
    """Insert the contacts that get each kind of email for KS, OK, and MO. No test expects an email to MO, so one sent there fails the test."""
    await generate_test_contacts(db_session, 'KS', 'OK', 'MO')


_OPENED_AT = datetime(2026, 7, 1, tzinfo=timezone.utc)
# Midnight UTC on July 1 is June 30 in the reference time zone (America/New_York, stored in
# ``compact_settings``), and the PA has 60 days from the day the application was opened
# (Rule 3 §3.7(a)(1)).
_RESUBMIT_BY = '2026-08-29'
_OPENED_ON = '2026-06-30'
# Midnight UTC on July 10 is July 9 in the reference time zone.
_DECIDED_ON = '2026-07-09'
_DECIDED_AT = datetime(2026, 7, 10, tzinfo=timezone.utc)
_WITHDRAWN_AT = datetime(2026, 7, 15, tzinfo=timezone.utc)
_PRIVILEGE_DEACTIVATED_AT = datetime(2026, 7, 15, tzinfo=timezone.utc)


async def _make_pa(session: AsyncSession) -> Practitioner:
    """Insert a PA named Pat Assistant, whose correspondence email is pat@demo.example."""
    return await make_practitioner(
        session,
        legal_first_name='Pat',
        legal_last_name='Assistant',
        correspondence_email='pat@demo.example',
    )


async def _get_user_of_pa(session: AsyncSession, application: ParticipationApplication) -> User:
    practitioner = await session.get_one(Practitioner, application.practitioner_id)
    return await session.get_one(User, practitioner.user_id)


async def _make_pa_and_application(
    session: AsyncSession,
    *,
    qualifying_license_state_code: str,
    opened_at: datetime = _OPENED_AT,
    **overrides: object,
) -> ParticipationApplication:
    """Insert the PA from ``_make_pa`` and their application to ``qualifying_license_state_code``, the state of qualifying license, opened at ``opened_at``.

    ``overrides`` replace the application's other columns.
    """
    return await make_application(
        session,
        await _make_pa(session),
        qualifying_license_state_code=qualifying_license_state_code,
        opened_at=opened_at,
        **overrides,
    )


async def _make_pa_and_application_kansas_found_eligible(
    session: AsyncSession, **overrides: object
) -> ParticipationApplication:
    """Insert the PA from ``_make_pa`` and their application that Kansas found eligible, with ``overrides`` replacing the application's columns."""
    return await make_eligible_application(
        session, await _make_pa(session), qualifying_license_state_code='KS', **overrides
    )


async def _make_deactivated_privilege(
    session: AsyncSession,
    application: ParticipationApplication,
    *,
    remote_state_code: str,
    deactivation_reason: DeactivationReason,
    deactivated_at: datetime = _PRIVILEGE_DEACTIVATED_AT,
) -> None:
    """Insert a privilege in ``remote_state_code`` from ``application``, deactivated at ``_PRIVILEGE_DEACTIVATED_AT`` for ``deactivation_reason``."""
    await make_privilege(
        session,
        await make_submitted_request(session, application, remote_state_code=remote_state_code),
        administrator_status=AdministratorStatus.INACTIVE,
        deactivation_reason=deactivation_reason,
        deactivated_at=deactivated_at,
    )


def _withdraw_eligibility(application: ParticipationApplication) -> None:
    """Set ``application`` to eligibility withdrawn at ``_WITHDRAWN_AT`` because the qualifying license was revoked, without saving it."""
    application.status = ApplicationStatus.ELIGIBILITY_WITHDRAWN
    application.eligibility_withdrawn_at = _WITHDRAWN_AT
    application.eligibility_withdrawal_reason = 'Qualifying license revoked'


def test_every_application_handler_is_registered_with_the_worker(worker_handlers):
    registry = HandlerRegistry(worker_handlers)

    assert all(registry.get_handler_by_name(h.name) is h for h in applications.APPLICATION_HANDLERS)


async def test_a_new_pa_is_welcomed_at_their_correspondence_email(db_session):
    pa = await make_practitioner(
        db_session, legal_first_name='Pat', correspondence_email='pat@demo.example'
    )

    queued = await run_handler(
        db_session, applications.send_welcome, EventType.PRACTITIONER_REGISTERED, pa
    )

    assert queued == [('welcome', 'pat@demo.example', {'first_name': 'Pat'})]


async def test_a_pa_with_no_correspondence_email_is_welcomed_at_their_sign_in_email(db_session):
    user = await make_user(db_session, role='licensee', email='signin@demo.example')
    pa = await make_practitioner(
        db_session, user_id=user.id, legal_first_name=None, correspondence_email=None
    )

    queued = await run_handler(
        db_session, applications.send_welcome, EventType.PRACTITIONER_REGISTERED, pa
    )

    assert queued == [('welcome', 'signin@demo.example', {'first_name': None})]


async def test_a_registration_event_with_no_practitioner_id_raises_an_error_naming_the_event(
    db_session,
):
    ctx = await get_system_context(db_session)
    event_without_practitioner_id = DomainEvent(
        type=EventType.PRACTITIONER_REGISTERED,
        aggregate_type='practitioner',
        aggregate_id=None,
        aggregate_key='x',
    )

    with pytest.raises(
        ValueError, match=f'{event_without_practitioner_id.event_id} has no aggregate_id'
    ):
        await applications.send_welcome.run(db_session, ctx, event_without_practitioner_id)


async def test_a_submitted_application_emails_the_pa_and_the_state_of_qualifying_license(
    db_session, state_contacts
):
    application = await _make_pa_and_application(
        db_session, qualifying_license_state_code='KS', status=ApplicationStatus.SUBMITTED
    )

    queued = await run_handler(
        db_session,
        applications.send_application_submitted,
        EventType.APPLICATION_SUBMITTED,
        application,
    )

    assert queued == [
        (
            'application_submitted',
            'pat@demo.example',
            {'first_name': 'Pat', 'state_name': 'Kansas'},
        ),
        (
            'application_submitted_state',
            'ks-applications@demo.example',
            {
                'state_name': 'Kansas',
                'pa_name': 'Pat Assistant',
                'applied_on': _OPENED_ON,
                'application_id': str(application.public_id),
            },
        ),
    ]


async def test_an_information_request_email_gives_the_pa_the_deadline_and_not_the_states_note(
    db_session, state_contacts
):
    application = await _make_pa_and_application(
        db_session,
        qualifying_license_state_code='KS',
        opened_at=_OPENED_AT,
        status=ApplicationStatus.INFO_REQUESTED,
        request_note='Upload your NCCPA certificate; the one on file has expired.',
    )

    queued = await run_handler(
        db_session,
        applications.send_application_info_requested,
        EventType.APPLICATION_INFO_REQUESTED,
        application,
    )

    assert queued == [
        (
            'application_info_requested',
            'pat@demo.example',
            {'first_name': 'Pat', 'state_name': 'Kansas', 'resubmit_by': _RESUBMIT_BY},
        )
    ]


async def test_a_resubmission_emails_only_the_state_of_qualifying_license(
    db_session, state_contacts
):
    application = await _make_pa_and_application(
        db_session, qualifying_license_state_code='KS', status=ApplicationStatus.SUBMITTED
    )

    queued = await run_handler(
        db_session,
        applications.send_application_resubmitted,
        EventType.APPLICATION_RESUBMITTED,
        application,
    )

    assert queued == [
        ('application_resubmitted_state', 'ks-applications@demo.example', {'state_name': 'Kansas'})
    ]


async def test_an_eligible_decision_emails_the_pa_and_the_commission(db_session, state_contacts):
    application = await _make_pa_and_application_kansas_found_eligible(
        db_session, opened_at=_OPENED_AT, decided_at=_DECIDED_AT
    )

    queued = await run_handler(
        db_session,
        applications.send_application_decided,
        EventType.APPLICATION_ELIGIBLE,
        application,
    )

    assert queued == [
        (
            'application_eligible',
            'pat@demo.example',
            {
                'first_name': 'Pat',
                'state_name': 'Kansas',
                'applied_on': _OPENED_ON,
                'decided_on': _DECIDED_ON,
            },
        ),
        (
            'application_decided_commission',
            OPS_TEST_EMAIL,
            {'state_name': 'Kansas', 'eligible': True},
        ),
    ]


async def _make_application_kansas_denied(session: AsyncSession) -> ParticipationApplication:
    """Insert the PA from ``_make_pa`` and their application, which Kansas denied at ``_DECIDED_AT`` because the PA's NCCPA certification is not current."""
    return await _make_pa_and_application(
        session,
        qualifying_license_state_code='KS',
        status=ApplicationStatus.DENIED,
        denial_reason_code='nccpa_not_current',
        decided_at=_DECIDED_AT,
        decided_by=(await get_system_context(session)).user_id,
    )


async def test_a_denial_emails_the_pa_the_reason_and_tells_the_commission(db_session):
    application = await _make_application_kansas_denied(db_session)

    queued = await run_handler(
        db_session, applications.send_application_decided, EventType.APPLICATION_DENIED, application
    )

    assert queued == [
        (
            'application_denied',
            'pat@demo.example',
            {
                'first_name': 'Pat',
                'state_name': 'Kansas',
                'decided_on': _DECIDED_ON,
                'denial_reason': 'Does not hold current NCCPA certification',
            },
        ),
        (
            'application_decided_commission',
            OPS_TEST_EMAIL,
            {'state_name': 'Kansas', 'eligible': False},
        ),
    ]


async def test_a_decision_queues_no_commission_email_when_no_commission_address_is_configured(
    db_session, monkeypatch
):
    monkeypatch.setattr(settings, 'commission_ops_email', '')
    application = await _make_application_kansas_denied(db_session)

    queued = await run_handler(
        db_session, applications.send_application_decided, EventType.APPLICATION_DENIED, application
    )

    assert queued == [
        (
            'application_denied',
            'pat@demo.example',
            {
                'first_name': 'Pat',
                'state_name': 'Kansas',
                'decided_on': _DECIDED_ON,
                'denial_reason': 'Does not hold current NCCPA certification',
            },
        )
    ]


async def test_an_application_the_pa_withdrew_emails_the_pa_and_the_state_of_qualifying_license(
    db_session, state_contacts
):
    application = await _make_pa_and_application(
        db_session,
        qualifying_license_state_code='KS',
        status=ApplicationStatus.WITHDRAWN,
        withdrawn_at=_WITHDRAWN_AT,
    )

    queued = await run_handler(
        db_session,
        applications.send_application_withdrawn,
        EventType.APPLICATION_WITHDRAWN,
        application,
        caused_by=await _get_user_of_pa(db_session, application),
    )

    assert queued == [
        (
            'application_withdrawn',
            'pat@demo.example',
            {'first_name': 'Pat', 'state_name': 'Kansas'},
        ),
        ('application_withdrawn_state', 'ks-applications@demo.example', {'state_name': 'Kansas'}),
    ]


@pytest.mark.parametrize('role', ['state_staff', 'state_admin'])
async def test_an_application_the_state_withdrew_emails_only_the_pa_with_the_day_the_60_days_ended(
    db_session, state_contacts, role
):
    application = await _make_pa_and_application(
        db_session,
        qualifying_license_state_code='KS',
        status=ApplicationStatus.WITHDRAWN,
        withdrawn_at=_WITHDRAWN_AT,
    )

    queued = await run_handler(
        db_session,
        applications.send_application_withdrawn,
        EventType.APPLICATION_WITHDRAWN,
        application,
        caused_by=await make_user(db_session, role=role, state_code='KS'),
    )

    assert queued == [
        (
            'application_withdrawn_incomplete',
            'pat@demo.example',
            {'first_name': 'Pat', 'state_name': 'Kansas', 'resubmit_by': _RESUBMIT_BY},
        )
    ]


async def test_withdrawn_eligibility_emails_the_pa_and_a_remote_state_whose_privilege_it_deactivated(
    db_session, state_contacts
):
    """Withdrawing eligibility deactivates the PA's privileges, so each remote state that lost one is told.

    MO is not told: it had already deactivated its privilege itself, for a reason of its own,
    so the withdrawal changed nothing there.
    """
    application = await _make_pa_and_application_kansas_found_eligible(db_session)
    await _make_deactivated_privilege(
        db_session,
        application,
        remote_state_code='OK',
        deactivation_reason=DeactivationReason.ELIGIBILITY_WITHDRAWN,
    )
    await _make_deactivated_privilege(
        db_session,
        application,
        remote_state_code='MO',
        deactivation_reason=DeactivationReason.STATE_DEACTIVATED,
    )
    _withdraw_eligibility(application)

    queued = await run_handler(
        db_session,
        applications.send_eligibility_withdrawn,
        EventType.APPLICATION_ELIGIBILITY_WITHDRAWN,
        application,
    )

    assert queued == [
        (
            'application_eligibility_withdrawn',
            'pat@demo.example',
            {'first_name': 'Pat', 'state_name': 'Kansas'},
        ),
        (
            'application_eligibility_withdrawn_state',
            'ok-privileges@demo.example',
            {'state_name': 'Kansas', 'remote_state_name': 'Oklahoma'},
        ),
    ]


async def test_withdrawn_eligibility_does_not_email_a_state_whose_privilege_an_earlier_withdrawal_ended(
    db_session, state_contacts
):
    """A PA whose eligibility was withdrawn may apply again, be found eligible, and have it withdrawn again."""
    application = await _make_pa_and_application_kansas_found_eligible(db_session)
    await _make_deactivated_privilege(
        db_session,
        application,
        remote_state_code='OK',
        deactivation_reason=DeactivationReason.ELIGIBILITY_WITHDRAWN,
        deactivated_at=_OPENED_AT,
    )
    _withdraw_eligibility(application)

    queued = await run_handler(
        db_session,
        applications.send_eligibility_withdrawn,
        EventType.APPLICATION_ELIGIBILITY_WITHDRAWN,
        application,
    )

    assert queued == [
        (
            'application_eligibility_withdrawn',
            'pat@demo.example',
            {'first_name': 'Pat', 'state_name': 'Kansas'},
        )
    ]


async def test_withdrawn_eligibility_emails_a_remote_state_whose_privilege_is_still_active(
    db_session, state_contacts
):
    """The email handler can run before the privilege is deactivated, and the remote state is told either way."""
    application = await _make_pa_and_application_kansas_found_eligible(db_session)
    await make_privilege(
        db_session, await make_submitted_request(db_session, application, remote_state_code='OK')
    )
    _withdraw_eligibility(application)

    queued = await run_handler(
        db_session,
        applications.send_eligibility_withdrawn,
        EventType.APPLICATION_ELIGIBILITY_WITHDRAWN,
        application,
    )

    assert queued == [
        (
            'application_eligibility_withdrawn',
            'pat@demo.example',
            {'first_name': 'Pat', 'state_name': 'Kansas'},
        ),
        (
            'application_eligibility_withdrawn_state',
            'ok-privileges@demo.example',
            {'state_name': 'Kansas', 'remote_state_name': 'Oklahoma'},
        ),
    ]


async def test_a_handler_that_runs_twice_for_one_event_queues_each_email_once(
    db_session, state_contacts
):
    application = await _make_pa_and_application(
        db_session, qualifying_license_state_code='KS', status=ApplicationStatus.SUBMITTED
    )
    ctx = await get_system_context(db_session)
    event = await emit_event(db_session, ctx, EventType.APPLICATION_SUBMITTED, application)

    await applications.send_application_submitted.run(db_session, ctx, event)
    await applications.send_application_submitted.run(db_session, ctx, event)

    idempotency_keys = (await db_session.scalars(select(col(Notification.idempotency_key)))).all()
    assert sorted(idempotency_keys) == [
        f'{event.event_id}:application_submitted:pat@demo.example',
        f'{event.event_id}:application_submitted_state:ks-applications@demo.example',
    ]
