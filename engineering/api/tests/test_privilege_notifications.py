"""Privilege, payment, and qualifying license events email the PA, the states, and the Commission.

A remote state is a state the PA asks for a privilege in. The PA in these tests is licensed in
Kansas, their state of qualifying license.
"""

from datetime import date, datetime, timezone

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from licensing_api.config import settings
from licensing_api.context import get_system_context
from licensing_api.notifications import privileges
from licensing_api.repo.domain_event import EventType
from licensing_api.repo.participation_application import ParticipationApplication
from licensing_api.repo.privilege import AdministratorStatus, DeactivationReason
from licensing_api.repo.privilege_request import PrivilegeRequest, PrivilegeRequestStatus
from licensing_api.repo.qualifying_license import LicenseStatus, QualifyingLicense
from tests.factories import (
    make_eligible_application,
    make_paid_transaction,
    make_practitioner,
    make_privilege,
    make_qualifying_license,
    make_submitted_request,
)
from tests.notification_helpers import OPS_TEST_EMAIL, generate_test_contacts, run_handler

_PA_FIRST_NAME = 'Pat'
_PA_EMAIL = 'pat@demo.example'
_PAID_AT = datetime(2026, 6, 2, 14, tzinfo=timezone.utc)
_DECIDED_AT = datetime(2026, 7, 1, tzinfo=timezone.utc)
_DEACTIVATED_AT = datetime(2026, 7, 1, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
async def _set_commission_ops_email_and_state_contacts(db_session, monkeypatch):
    """Set the Commission's address, and insert contacts for KS, OK, MO, and CO. An email to a state a test does not expect fails that test."""
    monkeypatch.setattr(settings, 'commission_ops_email', OPS_TEST_EMAIL)
    await generate_test_contacts(db_session, 'KS', 'OK', 'MO', 'CO')


async def _make_eligible_kansas_application_for_a_pa(
    db_session: AsyncSession,
) -> ParticipationApplication:
    """Insert a PA whose first name is ``_PA_FIRST_NAME`` and correspondence email ``_PA_EMAIL``, and their eligible application with a Kansas qualifying license."""
    pa = await make_practitioner(
        db_session, legal_first_name=_PA_FIRST_NAME, correspondence_email=_PA_EMAIL
    )
    return await make_eligible_application(db_session, pa, qualifying_license_state_code='KS')


async def _make_privilege_request_from_a_kansas_pa(
    db_session: AsyncSession, *, remote_state_code: str, **overrides: object
) -> PrivilegeRequest:
    """Insert a PA licensed in Kansas and their paid request for a privilege in ``remote_state_code``. ``overrides`` replaces fields of the request."""
    application = await _make_eligible_kansas_application_for_a_pa(db_session)
    return await make_submitted_request(
        db_session, application, remote_state_code=remote_state_code, **overrides
    )


async def test_a_paid_request_tells_the_remote_state_and_sends_the_pa_nothing(db_session):
    request = await _make_privilege_request_from_a_kansas_pa(db_session, remote_state_code='OK')

    queued = await run_handler(
        db_session, privileges.send_privilege_requested, EventType.PRIVILEGE_REQUESTED, request
    )

    assert queued == [
        (
            'privilege_requested_state',
            'ok-privileges@demo.example',
            {'remote_state_name': 'Oklahoma'},
        ),
    ]


async def test_a_payment_sends_the_pa_one_receipt_with_each_fee_the_total_and_the_reference(
    db_session,
):
    application = await _make_eligible_kansas_application_for_a_pa(db_session)
    oklahoma_request = await make_submitted_request(db_session, application, remote_state_code='OK')
    missouri_request = await make_submitted_request(db_session, application, remote_state_code='MO')
    # Each fee is the request it pays for, the state it is paid to (None for the Commission's
    # administrative fee), and its amount in cents.
    transaction = await make_paid_transaction(
        db_session,
        [
            (oklahoma_request, 'OK', 10_000),
            (oklahoma_request, None, 2_500),
            (missouri_request, 'MO', 12_500),
        ],
        paid_at=_PAID_AT,
    )

    queued = await run_handler(
        db_session, privileges.send_payment_receipt, EventType.PAYMENT_PAID, transaction
    )

    assert queued == [
        (
            'payment_paid',
            _PA_EMAIL,
            {
                'first_name': _PA_FIRST_NAME,
                'remote_state_names': ['Oklahoma', 'Missouri'],
                'paid_on': _PAID_AT.date().isoformat(),
                'payment_reference': str(transaction.public_id),
                'fees': [
                    {'description': 'Oklahoma Compact Privilege fee', 'amount_cents': 10_000},
                    {
                        'description': 'PA Compact Administrative Fee (Oklahoma)',
                        'amount_cents': 2_500,
                    },
                    {'description': 'Missouri Compact Privilege fee', 'amount_cents': 12_500},
                ],
                'total_cents': 25_000,
            },
        ),
    ]


async def test_an_issued_privilege_emails_the_pa_the_state_of_qualifying_license_and_the_commission(
    db_session,
):
    request = await _make_privilege_request_from_a_kansas_pa(
        db_session, remote_state_code='OK', ql_expires_on_snapshot=date(2027, 12, 31)
    )
    privilege = await make_privilege(db_session, request, privilege_number='PA-OK-000042')

    queued = await run_handler(
        db_session, privileges.send_privilege_issued, EventType.PRIVILEGE_ISSUED, privilege
    )

    assert queued == [
        (
            'privilege_issued',
            _PA_EMAIL,
            {
                'first_name': _PA_FIRST_NAME,
                'remote_state_name': 'Oklahoma',
                'privilege_number': 'PA-OK-000042',
                'expires_on': '2027-12-31',
            },
        ),
        (
            'privilege_issued_staff',
            'ks-applications@demo.example',
            {'remote_state_name': 'Oklahoma'},
        ),
        ('privilege_issued_staff', OPS_TEST_EMAIL, {'remote_state_name': 'Oklahoma'}),
    ]


async def test_a_denied_request_emails_the_pa_the_state_of_qualifying_license_and_the_commission(
    db_session,
):
    request = await _make_privilege_request_from_a_kansas_pa(
        db_session,
        remote_state_code='OK',
        status=PrivilegeRequestStatus.DENIED,
        decided_at=_DECIDED_AT,
        decided_by=(await get_system_context(db_session)).user_id,
        denial_reason_code='nccpa_not_current',
    )

    queued = await run_handler(
        db_session, privileges.send_privilege_denied, EventType.PRIVILEGE_DENIED, request
    )

    assert queued == [
        (
            'privilege_denied',
            _PA_EMAIL,
            {
                'first_name': _PA_FIRST_NAME,
                'remote_state_name': 'Oklahoma',
                'denial_reason': 'Does not hold current NCCPA certification',
            },
        ),
        (
            'privilege_denied_staff',
            'ks-applications@demo.example',
            {'remote_state_name': 'Oklahoma'},
        ),
        ('privilege_denied_staff', OPS_TEST_EMAIL, {'remote_state_name': 'Oklahoma'}),
    ]


async def test_a_deactivation_emails_the_pa_the_states_note_and_tells_the_remote_state(db_session):
    privilege = await make_privilege(
        db_session,
        await _make_privilege_request_from_a_kansas_pa(db_session, remote_state_code='OK'),
        privilege_number='PA-OK-000042',
        administrator_status=AdministratorStatus.INACTIVE,
        deactivation_reason=DeactivationReason.STATE_DEACTIVATED,
        deactivated_at=_DEACTIVATED_AT,
        deactivation_note='Supervision agreement lapsed.',
    )

    queued = await run_handler(
        db_session,
        privileges.send_privilege_deactivated,
        EventType.PRIVILEGE_DEACTIVATED,
        privilege,
    )

    assert queued == [
        (
            'privilege_deactivated',
            _PA_EMAIL,
            {
                'first_name': _PA_FIRST_NAME,
                'remote_state_name': 'Oklahoma',
                'privilege_number': 'PA-OK-000042',
                'note': 'Supervision agreement lapsed.',
            },
        ),
        (
            'privilege_deactivated_state',
            'ok-privileges@demo.example',
            {'remote_state_name': 'Oklahoma', 'privilege_number': 'PA-OK-000042'},
        ),
    ]


async def test_a_privilege_that_ended_because_eligibility_was_withdrawn_emails_no_one(db_session):
    """The email about the withdrawn eligibility already tells the PA and the remote state."""
    privilege = await make_privilege(
        db_session,
        await _make_privilege_request_from_a_kansas_pa(db_session, remote_state_code='OK'),
        administrator_status=AdministratorStatus.INACTIVE,
        deactivation_reason=DeactivationReason.ELIGIBILITY_WITHDRAWN,
        deactivated_at=_DEACTIVATED_AT,
    )

    queued = await run_handler(
        db_session,
        privileges.send_privilege_deactivated,
        EventType.PRIVILEGE_DEACTIVATED,
        privilege,
    )

    assert queued == []


@pytest.mark.parametrize(
    ('event_type', 'template'),
    [
        (EventType.PRIVILEGE_EXPIRING, 'privilege_expiring'),
        (EventType.PRIVILEGE_EXPIRED, 'privilege_expired'),
    ],
    ids=['expiring_soon', 'expired'],
)
async def test_a_privilege_that_is_expiring_or_has_expired_emails_only_the_pa(
    db_session, event_type, template
):
    request = await _make_privilege_request_from_a_kansas_pa(
        db_session, remote_state_code='OK', ql_expires_on_snapshot=date(2027, 12, 31)
    )
    privilege = await make_privilege(db_session, request, privilege_number='PA-OK-000042')

    queued = await run_handler(db_session, privileges.send_privilege_expiry, event_type, privilege)

    assert queued == [
        (
            template,
            _PA_EMAIL,
            {
                'first_name': _PA_FIRST_NAME,
                'remote_state_name': 'Oklahoma',
                'privilege_number': 'PA-OK-000042',
                'expires_on': '2027-12-31',
            },
        )
    ]


async def _mark_kansas_license_inactive(
    db_session: AsyncSession, application: ParticipationApplication
) -> QualifyingLicense:
    """Set the status Kansas reports for the application's qualifying license to inactive, and return the license."""
    license = await db_session.get_one(QualifyingLicense, application.qualifying_license_id)
    license.state_reported_status = LicenseStatus.INACTIVE
    return license


async def test_a_license_status_change_emails_the_pa_and_a_remote_state_whose_privilege_is_active(
    db_session,
):
    application = await _make_eligible_kansas_application_for_a_pa(db_session)
    await make_privilege(
        db_session, await make_submitted_request(db_session, application, remote_state_code='OK')
    )
    license = await _mark_kansas_license_inactive(db_session, application)

    queued = await run_handler(
        db_session,
        privileges.send_license_status_changed,
        EventType.QUALIFYING_LICENSE_STATUS_CHANGED,
        license,
    )

    assert queued == [
        (
            'license_status_changed',
            _PA_EMAIL,
            {'first_name': _PA_FIRST_NAME, 'state_name': 'Kansas', 'status': 'inactive'},
        ),
        (
            'license_status_changed_state',
            'ok-privileges@demo.example',
            {'state_name': 'Kansas', 'status': 'inactive'},
        ),
    ]


async def test_a_license_status_change_emails_only_the_remote_states_whose_privilege_it_deactivated(
    db_session,
):
    """A remote state whose privilege was already deactivated because of the license is still told why.

    CO is not told: it had deactivated its privilege itself, for a reason of its own, so the
    license's new status changes nothing there.
    """
    application = await _make_eligible_kansas_application_for_a_pa(db_session)
    for remote_state_code, deactivation_reason in (
        ('MO', DeactivationReason.QUALIFYING_LICENSE_INACTIVE),
        ('CO', DeactivationReason.STATE_DEACTIVATED),
    ):
        await make_privilege(
            db_session,
            await make_submitted_request(
                db_session, application, remote_state_code=remote_state_code
            ),
            administrator_status=AdministratorStatus.INACTIVE,
            deactivation_reason=deactivation_reason,
            deactivated_at=_DEACTIVATED_AT,
        )
    license = await _mark_kansas_license_inactive(db_session, application)

    queued = await run_handler(
        db_session,
        privileges.send_license_status_changed,
        EventType.QUALIFYING_LICENSE_STATUS_CHANGED,
        license,
    )

    assert queued == [
        (
            'license_status_changed',
            _PA_EMAIL,
            {'first_name': _PA_FIRST_NAME, 'state_name': 'Kansas', 'status': 'inactive'},
        ),
        (
            'license_status_changed_state',
            'mo-privileges@demo.example',
            {'state_name': 'Kansas', 'status': 'inactive'},
        ),
    ]


async def test_a_status_change_to_a_license_no_pa_has_claimed_emails_no_one(db_session):
    """A state can report a license before any PA has registered and claimed it, so the license has no practitioner yet."""
    pa = await make_practitioner(db_session)
    unclaimed_license = await make_qualifying_license(db_session, pa, practitioner_id=None)

    queued = await run_handler(
        db_session,
        privileges.send_license_status_changed,
        EventType.QUALIFYING_LICENSE_STATUS_CHANGED,
        unclaimed_license,
    )

    assert queued == []
