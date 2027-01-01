"""A state's staff withdraw the eligibility of a PA they found eligible, which ends the PA's privileges and their requests for more."""

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
import stripe
from sqlmodel import col, select

from licensing_api.__main__ import app
from licensing_api.dependencies import get_payment_provider
from licensing_api.payments import CheckoutLine, PaymentProvider
from licensing_api.repo import eligibility_withdrawal
from licensing_api.repo.domain_event import DomainEvent, EventType
from licensing_api.repo.eligibility_withdrawal import find_eligible_application
from licensing_api.repo.fee import FeeType
from licensing_api.repo.history import ParticipationApplicationHistory, PrivilegeRequestHistory
from licensing_api.repo.participation_application import (
    ApplicationStatus,
    ParticipationApplication,
)
from licensing_api.repo.practitioner import Practitioner
from licensing_api.repo.privilege import AdministratorStatus, DeactivationReason, Privilege
from licensing_api.repo.privilege_request import PrivilegeRequest, PrivilegeRequestStatus
from licensing_api.repo.transaction import Transaction, TransactionLineItem, TransactionStatus
from licensing_api.repo.user import User
from licensing_api.stripe_payments import StripePayments, create_stripe_payments
from tests.conftest import TEST_SETTINGS
from tests.factories import (
    get_system_user_id,
    make_application,
    make_eligible_application,
    make_practitioner,
    make_privilege,
    make_submitted_request,
    make_user,
)

_REASON = 'The NCCPA certification lapsed and was not renewed.'
_RECEIVED_AT = datetime(2026, 10, 14, 17, tzinfo=UTC)
_ENDED_EARLIER_AT = datetime(2026, 11, 2, 17, tzinfo=UTC)


def _run_on_app_event_loop[T](client, coroutine_function: Callable[[], Awaitable[T]]) -> T:
    """Run ``coroutine_function`` on the app's event loop, where ``route_db_session`` lives."""
    return client.portal.call(coroutine_function)


def _to_json_time(instant: datetime) -> str:
    return instant.isoformat().replace('+00:00', 'Z')


def _make_kansas_staff(client, session, grants: list[str]) -> User:
    return _run_on_app_event_loop(
        client,
        lambda: make_user(session, role='state_staff', state_code='KS', permissions={'KS': grants}),
    )


@pytest.fixture
def ks_staff_who_may_write(client, route_db_session) -> User:
    return _make_kansas_staff(client, route_db_session, ['write'])


def _make_eligible_pa(
    client,
    session,
    *,
    privileges_in: tuple[str, ...] = (),
    qualifying_license_state_code: str = 'KS',
) -> tuple[Practitioner, ParticipationApplication, list[Privilege]]:
    """Insert Jordan Sample, found eligible by ``qualifying_license_state_code``, with an active privilege in each of ``privileges_in``."""

    async def _insert() -> tuple[Practitioner, ParticipationApplication, list[Privilege]]:
        practitioner = await make_practitioner(
            session, legal_first_name='Jordan', legal_last_name='Sample'
        )
        application = await make_eligible_application(
            session,
            practitioner,
            qualifying_license_state_code=qualifying_license_state_code,
            opened_at=_RECEIVED_AT,
        )
        privileges = [
            await make_privilege(
                session, await make_submitted_request(session, application, remote_state_code=code)
            )
            for code in privileges_in
        ]
        return practitioner, application, privileges

    return _run_on_app_event_loop(client, _insert)


def _make_privilege_request(
    client, session, application: ParticipationApplication, **fields: Any
) -> PrivilegeRequest:
    return _run_on_app_event_loop(
        client, lambda: make_submitted_request(session, application, **fields)
    )


def _make_unpaid_privilege_request(
    client, session, application: ParticipationApplication, remote_state_code: str
) -> PrivilegeRequest:
    return _make_privilege_request(
        client,
        session,
        application,
        remote_state_code=remote_state_code,
        status=PrivilegeRequestStatus.PENDING_PAYMENT,
        submitted_at=None,
    )


def _post_eligibility_withdrawal(
    client, auth_header, staff: User, application: ParticipationApplication, body: Any = None
):
    return client.post(
        f'/api/states/KS/applications/{application.public_id}/withdraw-eligibility',
        headers=auth_header(staff.email),
        json={'reason': _REASON} if body is None else body,
    )


def _refresh_from_database(client, session, *records: Any) -> None:
    async def _refresh() -> None:
        for record in records:
            await session.refresh(record)

    _run_on_app_event_loop(client, _refresh)


def _fetch_events(client, session) -> list[DomainEvent]:
    async def _select_events() -> list[DomainEvent]:
        return list(
            (await session.scalars(select(DomainEvent).order_by(col(DomainEvent.id)))).all()
        )

    return _run_on_app_event_loop(client, _select_events)


def test_withdrawing_eligibility_returns_the_application_and_the_states_whose_privileges_ended(
    client, auth_header, route_db_session, ks_staff_who_may_write
):
    practitioner, application, _ = _make_eligible_pa(
        client, route_db_session, privileges_in=('OK', 'MO')
    )

    response = _post_eligibility_withdrawal(
        client, auth_header, ks_staff_who_may_write, application
    )

    assert response.status_code == 200, response.text
    row = response.json()['data']
    assert row == {
        'id': str(application.public_id),
        'practitioner_id': str(practitioner.public_id),
        'name': 'Jordan Sample',
        'status': 'eligibility_withdrawn',
        'opened_at': '2026-10-14T17:00:00Z',
        'age_days': row['age_days'],  # counts up to the day the test runs
        'requested_at': None,
        'resubmit_by': None,
        'days_left': None,
        'is_incomplete': False,
        'decided_at': _to_json_time(application.decided_at),
        'withdrawn_at': None,
        'privilege_state_codes': ['MO', 'OK'],
    }


def test_withdrawing_eligibility_deactivates_each_active_privilege_at_the_same_moment(
    client, auth_header, route_db_session, ks_staff_who_may_write
):
    _, application, privileges = _make_eligible_pa(
        client, route_db_session, privileges_in=('OK', 'MO')
    )

    _post_eligibility_withdrawal(client, auth_header, ks_staff_who_may_write, application)

    _refresh_from_database(client, route_db_session, application, *privileges)
    assert application.eligibility_withdrawn_at is not None
    # No note: the PA and the remote states can read it, and only Kansas may read the reason.
    assert [
        (p.administrator_status, p.deactivation_reason, p.deactivated_at, p.deactivation_note)
        for p in privileges
    ] == [
        (
            AdministratorStatus.INACTIVE,
            DeactivationReason.ELIGIBILITY_WITHDRAWN,
            application.eligibility_withdrawn_at,
            None,
        )
    ] * 2


def test_withdrawing_eligibility_leaves_out_a_privilege_that_had_already_ended(
    client, auth_header, route_db_session, ks_staff_who_may_write
):
    _, application, [oklahoma] = _make_eligible_pa(client, route_db_session, privileges_in=('OK',))

    async def _insert_privilege_missouri_ended() -> Privilege:
        return await make_privilege(
            route_db_session,
            await make_submitted_request(route_db_session, application, remote_state_code='MO'),
            administrator_status=AdministratorStatus.INACTIVE,
            deactivation_reason=DeactivationReason.STATE_DEACTIVATED,
            deactivated_at=_ENDED_EARLIER_AT,
        )

    missouri = _run_on_app_event_loop(client, _insert_privilege_missouri_ended)

    response = _post_eligibility_withdrawal(
        client, auth_header, ks_staff_who_may_write, application
    )

    assert response.json()['data']['privilege_state_codes'] == ['OK']
    _refresh_from_database(client, route_db_session, oklahoma, missouri)
    assert oklahoma.deactivation_reason == DeactivationReason.ELIGIBILITY_WITHDRAWN
    assert (missouri.deactivation_reason, missouri.deactivated_at) == (
        DeactivationReason.STATE_DEACTIVATED,
        _ENDED_EARLIER_AT,
    )


def test_withdrawing_eligibility_withdraws_the_unpaid_and_the_submitted_privilege_request(
    client, auth_header, route_db_session, ks_staff_who_may_write
):
    _, application, _ = _make_eligible_pa(client, route_db_session)
    unpaid = _make_unpaid_privilege_request(client, route_db_session, application, 'MO')
    submitted = _make_privilege_request(
        client, route_db_session, application, remote_state_code='OK'
    )

    response = _post_eligibility_withdrawal(
        client, auth_header, ks_staff_who_may_write, application
    )

    assert response.json()['data']['privilege_state_codes'] == []
    _refresh_from_database(client, route_db_session, application, unpaid, submitted)
    assert application.eligibility_withdrawn_at is not None
    assert [(r.status, r.withdrawn_at, r.updated_by) for r in (unpaid, submitted)] == [
        ('withdrawn', application.eligibility_withdrawn_at, ks_staff_who_may_write.id)
    ] * 2


def _withdraw_eligibility_of_a_pa_with_two_open_requests(
    client, auth_header, session, staff
) -> tuple[ParticipationApplication, PrivilegeRequest, PrivilegeRequest]:
    """Withdraws the eligibility of a PA with an unpaid request in MO and a submitted one in OK.

    Returns the application and the two requests, unpaid first.
    """
    _, application, _ = _make_eligible_pa(client, session)
    unpaid = _make_unpaid_privilege_request(client, session, application, 'MO')
    submitted = _make_privilege_request(client, session, application, remote_state_code='OK')
    _post_eligibility_withdrawal(client, auth_header, staff, application)
    return application, unpaid, submitted


def _fetch_privilege_request_history(client, session) -> list[PrivilegeRequestHistory]:
    async def _select_privilege_request_history() -> list[PrivilegeRequestHistory]:
        statement = select(PrivilegeRequestHistory).order_by(col(PrivilegeRequestHistory.id))
        return list((await session.scalars(statement)).all())

    return _run_on_app_event_loop(client, _select_privilege_request_history)


def test_withdrawing_eligibility_records_a_history_row_for_each_request_it_withdraws(
    client, auth_header, route_db_session, ks_staff_who_may_write
):
    _, unpaid, submitted = _withdraw_eligibility_of_a_pa_with_two_open_requests(
        client, auth_header, route_db_session, ks_staff_who_may_write
    )

    history = _fetch_privilege_request_history(client, route_db_session)
    assert [(row.entity_id, row.changed_by) for row in history] == [
        (unpaid.id, ks_staff_who_may_write.id),
        (submitted.id, ks_staff_who_may_write.id),
    ]


def test_withdrawing_eligibility_records_a_privilege_withdrawn_event_for_each_request_it_withdraws(
    client, auth_header, route_db_session, ks_staff_who_may_write
):
    application, unpaid, submitted = _withdraw_eligibility_of_a_pa_with_two_open_requests(
        client, auth_header, route_db_session, ks_staff_who_may_write
    )

    events = _fetch_events(client, route_db_session)
    assert [(event.type, event.aggregate_id, event.payload) for event in events] == [
        (EventType.APPLICATION_ELIGIBILITY_WITHDRAWN, application.id, {}),
        (EventType.PRIVILEGE_WITHDRAWN, unpaid.id, {}),
        (EventType.PRIVILEGE_WITHDRAWN, submitted.id, {}),
    ]


def test_withdrawing_eligibility_leaves_a_privilege_request_the_state_denied_as_it_was(
    client, auth_header, route_db_session, ks_staff_who_may_write
):
    _, application, _ = _make_eligible_pa(client, route_db_session)
    denied = _make_privilege_request(
        client,
        route_db_session,
        application,
        status=PrivilegeRequestStatus.DENIED,
        decided_at=_ENDED_EARLIER_AT,
        decided_by=ks_staff_who_may_write.id,
        denial_reason_code='nccpa_not_current',
    )

    _post_eligibility_withdrawal(client, auth_header, ks_staff_who_may_write, application)

    _refresh_from_database(client, route_db_session, denied)
    assert (denied.status, denied.withdrawn_at) == ('denied', None)


def test_withdrawing_eligibility_leaves_another_pa_s_privilege_request_open(
    client, auth_header, route_db_session, ks_staff_who_may_write
):
    _, application, _ = _make_eligible_pa(client, route_db_session)
    _, other_application, _ = _make_eligible_pa(client, route_db_session)
    other_request = _make_privilege_request(client, route_db_session, other_application)

    _post_eligibility_withdrawal(client, auth_header, ks_staff_who_may_write, application)

    _refresh_from_database(client, route_db_session, other_request)
    assert (other_request.status, other_request.withdrawn_at) == ('submitted', None)


def test_withdrawing_the_eligibility_of_a_pa_with_no_privileges_returns_no_states(
    client, auth_header, route_db_session, ks_staff_who_may_write
):
    _, application, _ = _make_eligible_pa(client, route_db_session)

    response = _post_eligibility_withdrawal(
        client, auth_header, ks_staff_who_may_write, application
    )

    assert response.status_code == 200, response.text
    assert response.json()['data']['privilege_state_codes'] == []


def test_withdrawing_eligibility_records_the_reason_without_outer_spaces_and_who_gave_it(
    client, auth_header, route_db_session, ks_staff_who_may_write
):
    _, application, _ = _make_eligible_pa(client, route_db_session)

    _post_eligibility_withdrawal(
        client, auth_header, ks_staff_who_may_write, application, {'reason': f'  {_REASON}\n'}
    )

    async def _select_latest_history_row() -> ParticipationApplicationHistory:
        statement = (
            select(ParticipationApplicationHistory)
            .where(col(ParticipationApplicationHistory.entity_id) == application.id)
            .order_by(col(ParticipationApplicationHistory.id).desc())
            .limit(1)
        )
        return (await route_db_session.scalars(statement)).one()

    row = _run_on_app_event_loop(client, _select_latest_history_row)
    _refresh_from_database(client, route_db_session, application)
    assert application.eligibility_withdrawal_reason == _REASON
    assert (row.changed_by, row.updated) == (
        ks_staff_who_may_write.id,
        {
            'status': 'eligibility_withdrawn',
            'eligibility_withdrawn_at': _to_json_time(application.eligibility_withdrawn_at),
            'eligibility_withdrawal_reason': _REASON,
        },
    )


def test_withdrawing_eligibility_emits_events_that_do_not_carry_the_reason(
    client, auth_header, route_db_session, ks_staff_who_may_write
):
    practitioner, application, [privilege] = _make_eligible_pa(
        client, route_db_session, privileges_in=('OK',)
    )

    _post_eligibility_withdrawal(client, auth_header, ks_staff_who_may_write, application)

    events = _fetch_events(client, route_db_session)
    assert [(event.type, event.aggregate_id, event.payload) for event in events] == [
        (EventType.APPLICATION_ELIGIBILITY_WITHDRAWN, application.id, {}),
        (
            EventType.PRIVILEGE_DEACTIVATED,
            privilege.id,
            {
                'privilege_id': privilege.id,
                'practitioner_id': practitioner.id,
                'remote_state_code': 'OK',
                'reason': 'eligibility_withdrawn',
            },
        ),
    ]


@pytest.mark.parametrize(
    'body',
    [
        pytest.param({}, id='no_reason'),
        pytest.param({'reason': '   '}, id='only_spaces'),
        pytest.param({'reason': 'x' * 4001}, id='longer_than_4000_characters'),
        pytest.param({'reason': _REASON, 'note': 'More'}, id='an_unknown_field'),
    ],
)
def test_withdrawing_eligibility_without_an_acceptable_reason_returns_422_and_changes_nothing(
    client, auth_header, route_db_session, ks_staff_who_may_write, body
):
    _, application, _ = _make_eligible_pa(client, route_db_session)

    response = _post_eligibility_withdrawal(
        client, auth_header, ks_staff_who_may_write, application, body
    )

    assert response.status_code == 422
    assert response.json()['code'] == 'VALIDATION_ERROR'
    _refresh_from_database(client, route_db_session, application)
    assert application.status == 'eligible'


def test_withdrawing_eligibility_before_the_state_has_decided_returns_409(
    client, auth_header, route_db_session, ks_staff_who_may_write
):
    async def _insert_submitted_application() -> ParticipationApplication:
        return await make_application(
            route_db_session,
            await make_practitioner(route_db_session),
            qualifying_license_state_code='KS',
            status=ApplicationStatus.SUBMITTED,
            opened_at=_RECEIVED_AT,
        )

    application = _run_on_app_event_loop(client, _insert_submitted_application)

    response = _post_eligibility_withdrawal(
        client, auth_header, ks_staff_who_may_write, application
    )

    assert response.status_code == 409
    assert response.json() == {
        'code': 'INVALID_TRANSITION',
        'details': ['An application that is submitted cannot become eligibility_withdrawn'],
    }


def test_withdrawing_eligibility_a_second_time_returns_409_and_keeps_the_first_reason(
    client, auth_header, route_db_session, ks_staff_who_may_write
):
    _, application, _ = _make_eligible_pa(client, route_db_session)
    _post_eligibility_withdrawal(client, auth_header, ks_staff_who_may_write, application)

    response = _post_eligibility_withdrawal(
        client, auth_header, ks_staff_who_may_write, application, {'reason': 'Another reason.'}
    )

    assert response.status_code == 409
    assert response.json() == {
        'code': 'INVALID_TRANSITION',
        'details': [
            'An application that is eligibility_withdrawn cannot become eligibility_withdrawn'
        ],
    }
    _refresh_from_database(client, route_db_session, application)
    assert application.eligibility_withdrawal_reason == _REASON


def test_staff_without_the_write_permission_withdrawing_eligibility_returns_403(
    client, auth_header, route_db_session
):
    _, application, _ = _make_eligible_pa(client, route_db_session)
    reader = _make_kansas_staff(client, route_db_session, ['read_private'])

    response = _post_eligibility_withdrawal(client, auth_header, reader, application)

    assert response.status_code == 403
    assert response.json() == {'code': 'FORBIDDEN', 'details': ['You need the write permission']}
    _refresh_from_database(client, route_db_session, application)
    assert application.status == 'eligible'


def test_withdrawing_the_eligibility_another_state_decided_returns_404(
    client, auth_header, route_db_session, ks_staff_who_may_write
):
    _, application, _ = _make_eligible_pa(
        client, route_db_session, qualifying_license_state_code='OK'
    )

    response = _post_eligibility_withdrawal(
        client, auth_header, ks_staff_who_may_write, application
    )

    assert response.status_code == 404
    assert response.json()['code'] == 'NOT_FOUND'
    _refresh_from_database(client, route_db_session, application)
    assert application.status == 'eligible'


def test_a_failure_while_privileges_are_deactivated_returns_500_and_leaves_the_pa_eligible(
    client, auth_header, route_db_session, ks_staff_who_may_write, monkeypatch
):
    _, application, _ = _make_eligible_pa(client, route_db_session, privileges_in=('OK',))
    _run_on_app_event_loop(client, route_db_session.commit)

    async def _fail(*_arguments: Any, **_options: Any) -> None:
        raise RuntimeError('The database connection was lost')

    monkeypatch.setattr(eligibility_withdrawal, 'deactivate_privileges', _fail)

    response = _post_eligibility_withdrawal(
        client, auth_header, ks_staff_who_may_write, application
    )

    assert response.status_code == 500
    # The app closes a failed request's session, which undoes whatever it had not committed.
    _run_on_app_event_loop(client, route_db_session.rollback)
    _refresh_from_database(client, route_db_session, application)
    assert (application.status, application.eligibility_withdrawn_at) == ('eligible', None)


_MISSOURI_FEE_CENTS = 10000


def _open_checkout_for(client, session, request: PrivilegeRequest) -> Transaction:
    """Open a checkout for ``request`` in the Stripe mock and record its transaction, as the PA starting to pay does."""

    async def _open() -> Transaction:
        transaction = Transaction(
            practitioner_id=request.practitioner_id,
            amount_cents=_MISSOURI_FEE_CENTS,
            provider_ref='',
            created_by=await get_system_user_id(session),
        )
        redirect = await create_stripe_payments(TEST_SETTINGS).create_checkout(
            reference=transaction.public_id,
            idempotency_key=transaction.idempotency_key,
            lines=[CheckoutLine('Missouri privilege fee', _MISSOURI_FEE_CENTS)],
            customer_email='jordan@sample-pa.example',
            success_url='http://localhost:3000/privileges/paid',
            cancel_url='http://localhost:3000/privileges/checkout',
        )
        transaction.provider_ref = redirect.provider_ref
        session.add(transaction)
        await session.flush()
        session.add(
            TransactionLineItem(
                transaction_id=transaction.id,  # type: ignore[arg-type]  # flushed above, so it has an id
                privilege_request_id=request.id,  # type: ignore[arg-type]  # an inserted request has an id
                state_code='MO',
                fee_type=FeeType.PRIVILEGE,
                amount_cents=_MISSOURI_FEE_CENTS,
                created_by=transaction.created_by,
            )
        )
        await session.commit()
        return transaction

    return _run_on_app_event_loop(client, _open)


def _make_eligible_pa_paying_in_missouri(
    client, session
) -> tuple[ParticipationApplication, PrivilegeRequest, Transaction]:
    """Insert an eligible PA with a request awaiting payment in MO, and a checkout open for it."""
    _, application, _ = _make_eligible_pa(client, session)
    unpaid = _make_unpaid_privilege_request(client, session, application, 'MO')
    return application, unpaid, _open_checkout_for(client, session, unpaid)


def _read_checkout_status_at_stripe(provider_ref: str) -> str:
    response = httpx.get(
        f'{TEST_SETTINGS.stripe_api_url}/v1/checkout/sessions/{provider_ref}',
        headers={'Authorization': f'Bearer {TEST_SETTINGS.stripe_secret_key}'},
    )
    return response.json()['status']


def _post_eligibility_withdrawal_with_payment_provider(
    client,
    auth_header,
    staff: User,
    application: ParticipationApplication,
    provider: PaymentProvider,
):
    app.dependency_overrides[get_payment_provider] = lambda: provider
    try:
        return _post_eligibility_withdrawal(client, auth_header, staff, application)
    finally:
        app.dependency_overrides.pop(get_payment_provider)


def _read_after_a_refused_withdrawal(
    client,
    session,
    application: ParticipationApplication,
    request: PrivilegeRequest,
    transaction: Transaction,
) -> tuple[str, str, str]:
    """Return the application's, the request's, and the transaction's status once the route's uncommitted changes are undone."""
    # The app closes a failed request's session, which undoes whatever it had not committed.
    _run_on_app_event_loop(client, session.rollback)
    _refresh_from_database(client, session, application, request, transaction)
    return application.status, request.status, transaction.status


def test_withdrawing_eligibility_ends_the_checkout_open_for_an_unpaid_request(
    client, auth_header, route_db_session, ks_staff_who_may_write
):
    application, unpaid, transaction = _make_eligible_pa_paying_in_missouri(
        client, route_db_session
    )

    response = _post_eligibility_withdrawal(
        client, auth_header, ks_staff_who_may_write, application
    )

    assert response.status_code == 200
    _refresh_from_database(client, route_db_session, unpaid, transaction)
    assert (unpaid.status, transaction.status) == (
        PrivilegeRequestStatus.WITHDRAWN,
        TransactionStatus.EXPIRED,
    )
    assert _read_checkout_status_at_stripe(transaction.provider_ref) == 'expired'


def test_withdrawing_eligibility_after_the_pa_paid_in_a_checkout_stripe_has_not_reported_returns_409(
    client, auth_header, route_db_session, ks_staff_who_may_write
):
    application, unpaid, transaction = _make_eligible_pa_paying_in_missouri(
        client, route_db_session
    )
    httpx.post(
        f'{TEST_SETTINGS.stripe_api_url}/pay/{transaction.provider_ref}', data={'action': 'pay'}
    )

    response = _post_eligibility_withdrawal(
        client, auth_header, ks_staff_who_may_write, application
    )

    assert (response.status_code, response.json()) == (
        409,
        {
            'code': 'CHECKOUT_ALREADY_PAID',
            'details': [
                'These requests were paid for in another checkout, which is being recorded'
            ],
        },
    )
    assert _read_after_a_refused_withdrawal(
        client, route_db_session, application, unpaid, transaction
    ) == ('eligible', PrivilegeRequestStatus.PENDING_PAYMENT, TransactionStatus.INITIATED)


def test_withdrawing_eligibility_when_stripe_cannot_be_reached_to_end_a_checkout_returns_503(
    client, auth_header, route_db_session, ks_staff_who_may_write
):
    application, unpaid, transaction = _make_eligible_pa_paying_in_missouri(
        client, route_db_session
    )
    http_client = stripe.HTTPXClient(timeout=1)
    unreachable = StripePayments(
        stripe.StripeClient(
            TEST_SETTINGS.stripe_secret_key,
            base_addresses={'api': 'http://localhost:1'},
            http_client=http_client,
        ),
        http_client,
        TEST_SETTINGS.stripe_webhook_secret,
    )

    response = _post_eligibility_withdrawal_with_payment_provider(
        client, auth_header, ks_staff_who_may_write, application, unreachable
    )

    assert (response.status_code, response.json()) == (
        503,
        {
            'code': 'PAYMENT_PROVIDER_UNAVAILABLE',
            'details': [
                "The PA's open payment page could not be closed. Try again in a few minutes."
            ],
        },
    )
    assert _read_after_a_refused_withdrawal(
        client, route_db_session, application, unpaid, transaction
    ) == ('eligible', PrivilegeRequestStatus.PENDING_PAYMENT, TransactionStatus.INITIATED)


def test_withdrawing_eligibility_when_stripe_refuses_to_end_a_checkout_returns_500(
    client, auth_header, route_db_session, ks_staff_who_may_write
):
    application, unpaid, transaction = _make_eligible_pa_paying_in_missouri(
        client, route_db_session
    )
    refusing = create_stripe_payments(
        TEST_SETTINGS.model_copy(update={'stripe_secret_key': 'sk_test_wrong'})
    )

    response = _post_eligibility_withdrawal_with_payment_provider(
        client, auth_header, ks_staff_who_may_write, application, refusing
    )

    assert (response.status_code, response.json()) == (
        500,
        {'code': 'INTERNAL_ERROR', 'details': ['Internal server error']},
    )
    assert _read_after_a_refused_withdrawal(
        client, route_db_session, application, unpaid, transaction
    ) == ('eligible', PrivilegeRequestStatus.PENDING_PAYMENT, TransactionStatus.INITIATED)


def test_withdrawing_eligibility_a_second_time_leaves_the_pa_s_open_checkout_open(
    client, auth_header, route_db_session, ks_staff_who_may_write
):
    _, first_application, _ = _make_eligible_pa(client, route_db_session)
    _post_eligibility_withdrawal(client, auth_header, ks_staff_who_may_write, first_application)

    async def _find_the_pa_eligible_again() -> ParticipationApplication:
        practitioner = await route_db_session.get(Practitioner, first_application.practitioner_id)
        return await make_eligible_application(
            route_db_session,
            practitioner,
            qualifying_license_state_code='KS',
            opened_at=_RECEIVED_AT,
        )

    eligible_application = _run_on_app_event_loop(client, _find_the_pa_eligible_again)
    unpaid = _make_unpaid_privilege_request(client, route_db_session, eligible_application, 'MO')
    transaction = _open_checkout_for(client, route_db_session, unpaid)

    response = _post_eligibility_withdrawal(
        client, auth_header, ks_staff_who_may_write, first_application
    )

    assert response.status_code == 409
    _refresh_from_database(client, route_db_session, transaction)
    assert (transaction.status, _read_checkout_status_at_stripe(transaction.provider_ref)) == (
        TransactionStatus.INITIATED,
        'open',
    )


@pytest.mark.parametrize('for_update', [False, True], ids=['only_reading', 'locking'])
async def test_finding_the_eligible_application_of_an_eligible_pa_returns_it(
    db_session, for_update
):
    practitioner = await make_practitioner(db_session)
    application = await make_eligible_application(db_session, practitioner)
    assert practitioner.id is not None

    found = await find_eligible_application(db_session, practitioner.id, for_update=for_update)

    assert found == application


async def test_finding_the_eligible_application_of_a_pa_whose_eligibility_was_withdrawn_returns_none(
    db_session,
):
    practitioner = await make_practitioner(db_session)
    await make_eligible_application(
        db_session,
        practitioner,
        status=ApplicationStatus.ELIGIBILITY_WITHDRAWN,
        eligibility_withdrawn_at=_ENDED_EARLIER_AT,
        eligibility_withdrawal_reason=_REASON,
    )
    assert practitioner.id is not None

    assert await find_eligible_application(db_session, practitioner.id) is None
