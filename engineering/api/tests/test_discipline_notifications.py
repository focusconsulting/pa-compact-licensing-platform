"""Adverse action and SII events email every other state the PA holds a license or privilege in.

SII is significant investigative information: a state's report that such information exists
about a PA (Rule 4 §4.4(c)-(d)). The PA is never told of it (ML §8.C).
"""

from datetime import date

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from licensing_api.config import settings
from licensing_api.context import get_system_context
from licensing_api.notifications import discipline
from licensing_api.repo.adverse_action import AdverseActionTarget
from licensing_api.repo.domain_event import EventType
from licensing_api.repo.practitioner import Practitioner
from licensing_api.repo.privilege import Privilege
from licensing_api.repo.sii_report import SiiReport
from tests.factories import make_adverse_action, make_issued_privilege
from tests.notification_helpers import OPS_TEST_EMAIL, generate_test_contacts, run_handler


@pytest.fixture(autouse=True)
async def _set_commission_ops_email_and_state_contacts(db_session, monkeypatch):
    """Set the Commission's address, and insert contacts for KS, OK, and MO.

    The PA in these tests holds nothing in MO, so an email to MO fails the test.
    """
    monkeypatch.setattr(settings, 'commission_ops_email', OPS_TEST_EMAIL)
    await generate_test_contacts(db_session, 'KS', 'OK', 'MO')


async def _make_oklahoma_privilege_for_pat(db_session: AsyncSession) -> Privilege:
    """Insert a PA named Pat who is licensed in Kansas and holds a privilege in Oklahoma, set Pat's correspondence email to pat@demo.example, and return the privilege."""
    privilege = await make_issued_privilege(db_session, remote_state_code='OK')
    practitioner = await db_session.get_one(Practitioner, privilege.practitioner_id)
    practitioner.correspondence_email = 'pat@demo.example'
    return privilege


@pytest.mark.parametrize(
    ('event_type', 'template'),
    [
        (EventType.ADVERSE_ACTION_REPORTED, 'adverse_action_reported'),
        (EventType.ADVERSE_ACTION_LIFTED, 'adverse_action_lifted'),
    ],
    ids=['reported', 'lifted'],
)
async def test_an_adverse_action_against_a_privilege_emails_the_pa_the_other_state_and_the_commission(
    db_session, event_type, template
):
    privilege = await _make_oklahoma_privilege_for_pat(db_session)
    adverse_action = await make_adverse_action(
        db_session, privilege, reporting_state_code='OK', is_emergency=True
    )

    queued = await run_handler(
        db_session, discipline.send_adverse_action, event_type, adverse_action
    )

    expected_context = {
        'reporting_state_name': 'Oklahoma',
        'against_license': False,
        'is_emergency': True,
    }
    assert queued == [
        (template, 'pat@demo.example', expected_context | {'first_name': 'Pat'}),
        (f'{template}_staff', 'ks-discipline@demo.example', expected_context),
        (f'{template}_staff', OPS_TEST_EMAIL, expected_context),
    ], 'OK reported it, so only KS, where the PA is licensed, is told'


async def test_an_adverse_action_against_the_license_emails_the_pa_the_other_state_and_the_commission(
    db_session,
):
    privilege = await _make_oklahoma_privilege_for_pat(db_session)
    adverse_action = await make_adverse_action(
        db_session,
        privilege,
        against=AdverseActionTarget.QUALIFYING_LICENSE,
        privilege_id=None,
        qualifying_license_id=privilege.qualifying_license_id,
        reporting_state_code='KS',
        is_emergency=False,
    )

    queued = await run_handler(
        db_session,
        discipline.send_adverse_action,
        EventType.ADVERSE_ACTION_REPORTED,
        adverse_action,
    )

    expected_context = {
        'reporting_state_name': 'Kansas',
        'against_license': True,
        'is_emergency': False,
    }
    assert queued == [
        ('adverse_action_reported', 'pat@demo.example', expected_context | {'first_name': 'Pat'}),
        ('adverse_action_reported_staff', 'ok-discipline@demo.example', expected_context),
        ('adverse_action_reported_staff', OPS_TEST_EMAIL, expected_context),
    ], 'KS reported it, so only OK, where the PA holds a privilege, is told'


@pytest.mark.parametrize(
    ('event_type', 'template'),
    [(EventType.SII_FLAGGED, 'sii_flagged_state'), (EventType.SII_CLOSED, 'sii_closed_state')],
    ids=['flagged', 'closed'],
)
async def test_an_sii_report_emails_only_the_other_state_never_the_pa_or_the_commission(
    db_session, event_type, template
):
    privilege = await _make_oklahoma_privilege_for_pat(db_session)
    report = SiiReport(
        practitioner_id=privilege.practitioner_id,
        reporting_state_code='KS',
        qualifying_license_id=privilege.qualifying_license_id,
        description='Complaint under investigation.',
        contact_name='KS investigator',
        contact_email='investigations@ks.demo.example',
        determined_on=date(2026, 7, 1),
        created_by=(await get_system_context(db_session)).user_id,
    )
    db_session.add(report)

    queued = await run_handler(db_session, discipline.send_sii, event_type, report)

    assert queued == [
        (template, 'ok-discipline@demo.example', {'reporting_state_name': 'Kansas'}),
    ], 'KS reported it, so only OK, where the PA holds a privilege, is told'
