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


async def _deactivate_for_a_license_adverse_action(
    db_session: AsyncSession, practitioner: Practitioner
) -> list[Privilege]:
    """Deactivate every privilege of ``practitioner`` as of ``EFFECTIVE_DATE``, in the request ``req-cascade``."""
    assert practitioner.id is not None
    return await deactivate_privileges(
        db_session,
        await get_system_context(db_session, 'req-cascade'),
        practitioner_id=practitioner.id,
        reason=DeactivationReason.QUALIFYING_LICENSE_ADVERSE_ACTION,
        effective_at=EFFECTIVE_DATE,
        note='Reported by Kansas.',
    )


async def test_every_active_privilege_of_the_practitioner_is_marked_inactive(db_session):
    practitioner = await make_practitioner(db_session)
    oklahoma, missouri = await _make_privileges_in_states(db_session, practitioner, 'OK', 'MO')
    other_practitioners_privilege = await make_issued_privilege(db_session)

    deactivated = await _deactivate_for_a_license_adverse_action(db_session, practitioner)

    assert deactivated == [oklahoma, missouri]
    assert [
        (p.administrator_status, p.deactivation_reason, p.deactivated_at, p.deactivation_note)
        for p in deactivated
    ] == [
        (
            AdministratorStatus.INACTIVE,
            DeactivationReason.QUALIFYING_LICENSE_ADVERSE_ACTION,
            EFFECTIVE_DATE,
            'Reported by Kansas.',
        )
    ] * 2
    assert other_practitioners_privilege.administrator_status == AdministratorStatus.ACTIVE


async def test_deactivating_writes_a_history_row_for_each_privilege(db_session):
    practitioner = await make_practitioner(db_session)
    oklahoma, missouri = await _make_privileges_in_states(db_session, practitioner, 'OK', 'MO')

    await _deactivate_for_a_license_adverse_action(db_session, practitioner)

    rows = (
        await db_session.scalars(
            select(PrivilegeHistory)
            .where(col(PrivilegeHistory.entity_id).in_([oklahoma.id, missouri.id]))
            .order_by(col(PrivilegeHistory.entity_id))
        )
    ).all()
    changed_fields = {
        'administrator_status': 'inactive',
        'deactivation_reason': 'qualifying_license_adverse_action',
        'deactivated_at': '2026-09-01T00:00:00Z',
        'deactivation_note': 'Reported by Kansas.',
    }
    assert [(row.entity_id, row.effective_at, row.updated) for row in rows] == [
        (oklahoma.id, EFFECTIVE_DATE, changed_fields),
        (missouri.id, EFFECTIVE_DATE, changed_fields),
    ]


async def test_deactivating_emits_an_event_for_each_privilege(db_session):
    practitioner = await make_practitioner(db_session)
    oklahoma, missouri = await _make_privileges_in_states(db_session, practitioner, 'OK', 'MO')

    await _deactivate_for_a_license_adverse_action(db_session, practitioner)

    events = (
        await db_session.scalars(
            select(DomainEvent)
            .where(col(DomainEvent.type) == EventType.PRIVILEGE_DEACTIVATED)
            .order_by(col(DomainEvent.aggregate_id))
        )
    ).all()
    assert [(event.request_id, event.payload) for event in events] == [
        (
            'req-cascade',
            {
                'privilege_id': privilege.id,
                'practitioner_id': practitioner.id,
                'remote_state_code': privilege.remote_state_code,
                'reason': 'qualifying_license_adverse_action',
            },
        )
        for privilege in (oklahoma, missouri)
    ]


async def test_naming_a_remote_state_deactivates_only_the_privilege_there(db_session):
    practitioner = await make_practitioner(db_session)
    oklahoma, missouri = await _make_privileges_in_states(db_session, practitioner, 'OK', 'MO')
    assert practitioner.id is not None

    deactivated = await deactivate_privileges(
        db_session,
        await get_system_context(db_session),
        practitioner_id=practitioner.id,
        reason=DeactivationReason.STATE_DEACTIVATED,
        effective_at=EFFECTIVE_DATE,
        remote_state_code='MO',
    )

    assert deactivated == [missouri]
    assert oklahoma.administrator_status == AdministratorStatus.ACTIVE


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
