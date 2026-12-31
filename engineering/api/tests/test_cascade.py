"""deactivate_privileges: deactivating a practitioner's privileges, whatever the reason."""

from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.context import get_system_context
from licensing_api.repo.cascade import deactivate_privileges
from licensing_api.repo.domain_event import DomainEvent, EventType
from licensing_api.repo.history import PrivilegeHistory
from licensing_api.repo.practitioner import Practitioner
from licensing_api.repo.privilege import AdministratorStatus, DeactivationReason, Privilege
from tests.factories import (
    make_eligible_application,
    make_issued_privilege,
    make_practitioner,
    make_privilege,
    make_submitted_request,
)

EFFECTIVE_DATE = datetime(2026, 9, 1, tzinfo=timezone.utc)
_DEACTIVATION_NOTE = 'Reported by Kansas.'
_REQUEST_ID = 'req-cascade'


async def _make_privileges_in_states(
    session: AsyncSession, practitioner: Practitioner, *states: str
) -> list[Privilege]:
    """Insert an eligible application for ``practitioner`` and an active privilege in each of ``states``."""
    application = await make_eligible_application(session, practitioner)
    return [
        await make_privilege(
            session, await make_submitted_request(session, application, remote_state_code=state)
        )
        for state in states
    ]


async def _deactivate_privileges_for_a_license_adverse_action(
    session: AsyncSession, practitioner: Practitioner
) -> list[Privilege]:
    """Deactivate every privilege of ``practitioner`` as of ``EFFECTIVE_DATE``, with ``_DEACTIVATION_NOTE``, in the request ``_REQUEST_ID``, and return those deactivated."""
    assert practitioner.id is not None
    return await deactivate_privileges(
        session,
        await get_system_context(session, _REQUEST_ID),
        practitioner_id=practitioner.id,
        reason=DeactivationReason.QUALIFYING_LICENSE_ADVERSE_ACTION,
        effective_at=EFFECTIVE_DATE,
        note=_DEACTIVATION_NOTE,
    )


async def test_every_active_privilege_of_the_practitioner_is_marked_inactive(db_session):
    practitioner = await make_practitioner(db_session)
    ok_privilege, mo_privilege = await _make_privileges_in_states(
        db_session, practitioner, 'OK', 'MO'
    )
    other_practitioners_privilege = await make_issued_privilege(db_session)

    deactivated = await _deactivate_privileges_for_a_license_adverse_action(
        db_session, practitioner
    )

    assert deactivated == [ok_privilege, mo_privilege]
    assert [
        (p.administrator_status, p.deactivation_reason, p.deactivated_at, p.deactivation_note)
        for p in deactivated
    ] == [
        (
            AdministratorStatus.INACTIVE,
            DeactivationReason.QUALIFYING_LICENSE_ADVERSE_ACTION,
            EFFECTIVE_DATE,
            _DEACTIVATION_NOTE,
        )
    ] * 2
    assert other_practitioners_privilege.administrator_status == AdministratorStatus.ACTIVE


async def test_deactivating_writes_a_history_row_for_each_privilege(db_session):
    practitioner = await make_practitioner(db_session)
    ok_privilege, mo_privilege = await _make_privileges_in_states(
        db_session, practitioner, 'OK', 'MO'
    )

    await _deactivate_privileges_for_a_license_adverse_action(db_session, practitioner)

    rows = (
        await db_session.scalars(
            select(PrivilegeHistory)
            .where(col(PrivilegeHistory.entity_id).in_([ok_privilege.id, mo_privilege.id]))
            .order_by(col(PrivilegeHistory.entity_id))
        )
    ).all()
    changed_fields = {
        'administrator_status': 'inactive',
        'deactivation_reason': 'qualifying_license_adverse_action',
        'deactivated_at': '2026-09-01T00:00:00Z',
        'deactivation_note': _DEACTIVATION_NOTE,
    }
    assert [(row.entity_id, row.effective_at, row.updated) for row in rows] == [
        (ok_privilege.id, EFFECTIVE_DATE, changed_fields),
        (mo_privilege.id, EFFECTIVE_DATE, changed_fields),
    ]


async def test_deactivating_emits_an_event_for_each_privilege(db_session):
    practitioner = await make_practitioner(db_session)
    ok_privilege, mo_privilege = await _make_privileges_in_states(
        db_session, practitioner, 'OK', 'MO'
    )

    await _deactivate_privileges_for_a_license_adverse_action(db_session, practitioner)

    events = (
        await db_session.scalars(
            select(DomainEvent)
            .where(col(DomainEvent.type) == EventType.PRIVILEGE_DEACTIVATED)
            .order_by(col(DomainEvent.aggregate_id))
        )
    ).all()
    assert [(event.request_id, event.payload) for event in events] == [
        (
            _REQUEST_ID,
            {
                'privilege_id': privilege.id,
                'practitioner_id': practitioner.id,
                'remote_state_code': privilege.remote_state_code,
                'reason': 'qualifying_license_adverse_action',
            },
        )
        for privilege in (ok_privilege, mo_privilege)
    ]


async def test_naming_a_remote_state_deactivates_only_the_privilege_there(db_session):
    practitioner = await make_practitioner(db_session)
    ok_privilege, mo_privilege = await _make_privileges_in_states(
        db_session, practitioner, 'OK', 'MO'
    )
    assert practitioner.id is not None

    deactivated = await deactivate_privileges(
        db_session,
        await get_system_context(db_session),
        practitioner_id=practitioner.id,
        reason=DeactivationReason.STATE_DEACTIVATED,
        effective_at=EFFECTIVE_DATE,
        remote_state_code='MO',
    )

    assert deactivated == [mo_privilege]
    assert ok_privilege.administrator_status == AdministratorStatus.ACTIVE


async def test_a_privilege_that_is_already_inactive_keeps_its_first_reason(db_session):
    privilege = await make_issued_privilege(
        db_session,
        administrator_status=AdministratorStatus.INACTIVE,
        deactivation_reason=DeactivationReason.STATE_DEACTIVATED,
        deactivated_at=EFFECTIVE_DATE,
    )

    deactivated = await deactivate_privileges(
        db_session,
        await get_system_context(db_session),
        practitioner_id=privilege.practitioner_id,
        reason=DeactivationReason.ELIGIBILITY_WITHDRAWN,
        effective_at=datetime(2026, 10, 1, tzinfo=timezone.utc),
    )

    assert deactivated == []
    assert privilege.deactivation_reason == DeactivationReason.STATE_DEACTIVATED
