"""Storing an event with the change that caused it, and handler declarations (ADR-0009)."""

import uuid
from datetime import date

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from licensing_api.context import ChangeContext, get_system_context
from licensing_api.events import HandlerRegistry, handler
from licensing_api.repo.base import get_entity_ref
from licensing_api.repo.domain_event import (
    DomainEvent,
    DomainEventDelivery,
    EventType,
    OutsideTransactionError,
    emit_event,
)
from licensing_api.repo.state import State
from tests.factories import get_system_user_id, make_issued_privilege, make_user

# Every event type that has ever been released. Types are only ever added to this list,
# because events stored under a type keep it forever.
_SHIPPED_EVENT_TYPES = frozenset(
    {
        'practitioner.registered',
        'practitioner.profile_changed',
        'practitioner.email_change_requested',
        'practitioner.email_changed',
        'application.submitted',
        'application.info_requested',
        'application.resubmitted',
        'application.eligible',
        'application.denied',
        'application.withdrawn',
        'application.eligibility_withdrawn',
        'privilege.requested',
        'payment.declined',
        'privilege.issued',
        'privilege.denied',
        'privilege.deactivated',
        'privilege.expiring',
        'privilege.expired',
        'qualifying_license.recorded',
        'qualifying_license.status_changed',
        'qualifying_license.renewed',
        'adverse_action.reported',
        'adverse_action.lifted',
        'sii.flagged',
        'sii.closed',
        'document.uploaded',
        'document.scanned',
        'document.upload_cancelled',
        'state.configured',
        'state.went_live',
        'compact.fee_set',
        'user.invited',
        'user.mfa_reset',
        'payment.initiated',
        'payment.paid',
        'payment.expired',
        'privilege.selected',
        'privilege.withdrawn',
    }
)
# Event types that have been removed from EventType by the steps in "Renaming or removing an
# event type" in engineering/docs/platform-contract.md.
_RETIRED_EVENT_TYPES: frozenset[str] = frozenset({'payment.declined'})


def _get_current_event_types() -> set[str]:
    return {event_type.value for event_type in EventType}


def test_every_event_type_is_listed_in_shipped_event_types():
    """Fails when an event type is added without being recorded, so the test below can later notice if it is removed."""
    assert _get_current_event_types() - _SHIPPED_EVENT_TYPES == set(), (
        'Add new event types to _SHIPPED_EVENT_TYPES'
    )


def test_a_shipped_event_type_is_missing_from_the_code_only_if_it_is_listed_as_retired():
    """Stored events keep their type forever, so deleting or renaming a type would leave events no handler can read.

    This fails when a type that was released is no longer in EventType, until it is listed in
    ``_RETIRED_EVENT_TYPES``.
    """
    assert _SHIPPED_EVENT_TYPES - _get_current_event_types() == _RETIRED_EVENT_TYPES, (
        'An event type left EventType. Follow "Renaming or removing an event type" in '
        'engineering/docs/platform-contract.md, then add it to _RETIRED_EVENT_TYPES'
    )


async def _fetch_kansas(session: AsyncSession) -> State:
    """Return the state of Kansas, which the migrations insert."""
    state = await session.get(State, 'KS')
    assert state is not None
    return state


async def test_emit_event_outside_a_transaction_raises_outside_transaction_error(db_session):
    with pytest.raises(OutsideTransactionError):
        await emit_event(
            db_session,
            ChangeContext(user_id=1, request_id=None),
            EventType.SII_FLAGGED,
            State(code='KS', name='Kansas', created_by=1),
        )


async def test_emit_event_after_the_change_is_committed_raises_outside_transaction_error(
    db_session,
):
    """An event is stored in the same transaction as the change it reports, so that neither is saved without the other."""
    ctx = await get_system_context(db_session)
    privilege = await make_issued_privilege(db_session)
    await db_session.commit()

    with pytest.raises(OutsideTransactionError):
        await emit_event(db_session, ctx, EventType.PRIVILEGE_ISSUED, privilege)


async def test_emit_event_stores_the_record_the_acting_user_the_request_id_and_the_payload(
    db_session: AsyncSession,
):
    user = await make_user(db_session)
    privilege = await make_issued_privilege(db_session)
    ctx = ChangeContext(user_id=user.id, request_id='req-1')

    event = await emit_event(
        db_session,
        ctx,
        EventType.PRIVILEGE_ISSUED,
        privilege,
        {
            'privilege_id': privilege.id,
            'public_id': privilege.public_id,
            'expires_on': date(2027, 12, 31),
        },
    )

    assert event.model_dump(
        include={
            'type',
            'aggregate_type',
            'aggregate_id',
            'aggregate_key',
            'actor_user_id',
            'request_id',
            'payload',
        }
    ) == {
        'type': 'privilege.issued',
        'aggregate_type': 'privileges',
        'aggregate_id': privilege.id,
        'aggregate_key': None,
        'actor_user_id': user.id,
        'request_id': 'req-1',
        # A UUID and a date are stored as text.
        'payload': {
            'privilege_id': privilege.id,
            'public_id': str(privilege.public_id),
            'expires_on': '2027-12-31',
        },
    }
    assert isinstance(event.event_id, uuid.UUID)


async def test_emit_event_identifies_a_state_by_its_code_because_a_state_has_no_numeric_id(
    db_session,
):
    event = await emit_event(
        db_session,
        await get_system_context(db_session),
        EventType.SII_FLAGGED,
        await _fetch_kansas(db_session),
    )

    assert event.model_dump(
        include={'aggregate_type', 'aggregate_id', 'aggregate_key', 'actor_user_id', 'payload'}
    ) == {
        'aggregate_type': 'states',
        'aggregate_id': None,
        'aggregate_key': 'KS',
        'actor_user_id': await get_system_user_id(db_session),
        'payload': {},
    }


async def test_get_entity_ref_raises_for_a_row_that_was_never_saved():
    with pytest.raises(ValueError, match='no key yet'):
        get_entity_ref(State(code='KS', name='Kansas', created_by=1))


async def test_get_entity_ref_raises_for_a_row_whose_primary_key_has_two_columns(db_session):
    event = await emit_event(
        db_session,
        await get_system_context(db_session),
        EventType.SII_FLAGGED,
        await _fetch_kansas(db_session),
    )
    # A delivery's primary key is its event ID together with its handler's name.
    delivery = DomainEventDelivery(event_id=event.event_id, handler='tests.example')
    db_session.add(delivery)
    await db_session.flush()

    with pytest.raises(ValueError, match='composite key'):
        get_entity_ref(delivery)


async def _do_nothing(session: AsyncSession, ctx: ChangeContext, event: DomainEvent) -> None:
    """A handler body for tests that only declare or register a handler and never run it."""
    return None


def test_handler_declares_its_name_event_types_and_function():
    declared_handler = handler('notifications.send_privilege_issued', EventType.PRIVILEGE_ISSUED)(
        _do_nothing
    )

    assert (declared_handler.name, declared_handler.event_types, declared_handler.run) == (
        'notifications.send_privilege_issued',
        frozenset({EventType.PRIVILEGE_ISSUED}),
        _do_nothing,
    )


@pytest.mark.parametrize(
    'name',
    ['send_privilege_issued', 'Notifications.send', 'licensing_api.handlers.send.x', ''],
    ids=['no_module', 'capital_letter', 'more_than_one_dot', 'empty'],
)
def test_handler_rejects_a_name_that_is_not_module_dot_action(name):
    with pytest.raises(ValueError, match='owning module'):
        handler(name, EventType.PRIVILEGE_ISSUED)


def test_handler_with_no_event_type_raises_value_error():
    with pytest.raises(ValueError, match='at least one event type'):
        handler('notifications.send_nothing')


def test_registry_rejects_two_handlers_with_one_name():
    first = handler('notifications.send', EventType.PRIVILEGE_ISSUED)(_do_nothing)
    second = handler('notifications.send', EventType.PRIVILEGE_DENIED)(_do_nothing)

    with pytest.raises(ValueError, match='Two handlers'):
        HandlerRegistry([first, second])


def test_registry_returns_the_handlers_for_an_event_type_in_registration_order():
    for_issued = handler('notifications.send_issued', EventType.PRIVILEGE_ISSUED)(_do_nothing)
    for_issued_or_denied = handler(
        'metrics.time_to_issue', EventType.PRIVILEGE_ISSUED, EventType.PRIVILEGE_DENIED
    )(_do_nothing)
    registry = HandlerRegistry([for_issued, for_issued_or_denied])

    assert registry.get_handlers_for_event(EventType.PRIVILEGE_ISSUED) == (
        for_issued,
        for_issued_or_denied,
    )
    assert registry.get_handlers_for_event(EventType.PRIVILEGE_DENIED) == (for_issued_or_denied,)
    assert registry.get_handlers_for_event(EventType.SII_CLOSED) == ()
