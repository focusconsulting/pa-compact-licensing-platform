"""Paying for privilege requests: the checkout route and Stripe's events, against the local Stripe mock."""

import hashlib
import hmac
import json
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date

import httpx
import pytest
import stripe
from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.__main__ import app
from licensing_api.dependencies import get_payment_provider
from licensing_api.repo.domain_event import DomainEvent, EventType
from licensing_api.repo.fee import Fee, FeeType
from licensing_api.repo.practitioner import Practitioner
from licensing_api.repo.privilege_request import PrivilegeRequest, PrivilegeRequestStatus
from licensing_api.repo.transaction import Transaction, TransactionLineItem, TransactionStatus
from licensing_api.repo.user import User
from licensing_api.stripe_payments import StripePayments, create_stripe_payments
from tests.conftest import TEST_SETTINGS
from tests.factories import (
    get_system_user_id,
    make_eligible_application,
    make_practitioner,
    make_submitted_request,
)

_CHECKOUT_ENDPOINT = '/api/me/payments/checkout'
_WEBHOOK_ENDPOINT = '/api/webhooks/stripe'
_PAYMENTS_ENDPOINT = '/api/me/transactions'
_OKLAHOMA_FEE_CENTS = 10_000
_MISSOURI_FEE_CENTS = 12_500


@dataclass(frozen=True)
class _PaWithRequests:
    """A PA with two privilege requests awaiting payment, to Oklahoma and to Missouri."""

    email: str
    practitioner: Practitioner
    oklahoma: PrivilegeRequest
    missouri: PrivilegeRequest

    @property
    def request_ids(self) -> list[str]:
        return [str(self.oklahoma.public_id), str(self.missouri.public_id)]


def _run_on_app_event_loop[T](
    client: TestClient, coroutine_function: Callable[[], Awaitable[T]]
) -> T:
    """Run ``coroutine_function`` on the event loop the app runs on, where ``route_db_session`` lives, and return its result."""
    assert client.portal is not None
    return client.portal.call(coroutine_function)


async def _add_privilege_fee(
    session: AsyncSession,
    state_code: str | None,
    cents: int,
    effective_from: date = date(2020, 1, 1),
) -> None:
    session.add(
        Fee(
            state_code=state_code,
            fee_type=FeeType.PRIVILEGE,
            amount_cents=cents,
            effective_from=effective_from,
            created_by=await get_system_user_id(session),
        )
    )
    await session.flush()


@pytest.fixture
def pa(client, route_db_session) -> _PaWithRequests:
    """Insert an eligible PA with requests to Oklahoma and Missouri awaiting payment, and each state's privilege fee."""

    async def _make() -> _PaWithRequests:
        await _add_privilege_fee(route_db_session, 'OK', _OKLAHOMA_FEE_CENTS)
        await _add_privilege_fee(route_db_session, 'MO', _MISSOURI_FEE_CENTS)
        practitioner = await make_practitioner(route_db_session)
        application = await make_eligible_application(route_db_session, practitioner)
        awaiting_payment = {
            'status': PrivilegeRequestStatus.PENDING_PAYMENT,
            'submitted_at': None,
            'ql_expires_on_snapshot': None,
        }
        oklahoma = await make_submitted_request(route_db_session, application, **awaiting_payment)
        missouri = await make_submitted_request(
            route_db_session, application, remote_state_code='MO', **awaiting_payment
        )
        user = await route_db_session.get_one(User, practitioner.user_id)
        return _PaWithRequests(user.email, practitioner, oklahoma, missouri)

    return client.portal.call(_make)


@pytest.fixture
def stripe_mock():
    """The mock's payment page and its list of the events it sent, which a test uses as the PA's browser and Stripe would."""
    with httpx.Client(base_url=TEST_SETTINGS.stripe_api_url) as mock:
        yield mock


def _start_checkout(client, pa_auth_header, pa: _PaWithRequests, request_ids=None):
    return client.post(
        _CHECKOUT_ENDPOINT,
        json={'privilege_request_ids': pa.request_ids if request_ids is None else request_ids},
        headers=pa_auth_header(pa.email),
    )


def _session_id_of(checkout_url: str) -> str:
    return checkout_url.rsplit('/', 1)[1]


def _deliver_last_event_about(client, stripe_mock, session_id: str):
    """Post the API the last event the mock sent about the session, as Stripe would."""
    deliveries = stripe_mock.get('/mock/deliveries').json()['data']
    delivery = next(
        d
        for d in reversed(deliveries)
        if json.loads(d['payload'])['data']['object']['id'] == session_id
    )
    return client.post(
        _WEBHOOK_ENDPOINT,
        content=delivery['payload'],
        headers={'Stripe-Signature': delivery['signature'], 'Content-Type': 'application/json'},
    )


def _pay_and_deliver(client, stripe_mock, session_id: str):
    stripe_mock.post(f'/pay/{session_id}', data={'action': 'pay'})
    return _deliver_last_event_about(client, stripe_mock, session_id)


def _fetch_transactions(client, session: AsyncSession, pa: _PaWithRequests) -> list[Transaction]:
    async def _fetch() -> list[Transaction]:
        statement = (
            select(Transaction)
            .where(col(Transaction.practitioner_id) == pa.practitioner.id)
            .order_by(col(Transaction.id))
            .execution_options(populate_existing=True)
        )
        return list((await session.scalars(statement)).all())

    return _run_on_app_event_loop(client, _fetch)


def _fetch_line_items(client, session: AsyncSession, transaction: Transaction) -> list[tuple]:
    async def _fetch() -> list[tuple]:
        statement = (
            select(TransactionLineItem)
            .where(col(TransactionLineItem.transaction_id) == transaction.id)
            .order_by(col(TransactionLineItem.id))
        )
        return [
            (line.privilege_request_id, line.state_code, line.fee_type, line.amount_cents)
            for line in (await session.scalars(statement)).all()
        ]

    return _run_on_app_event_loop(client, _fetch)


def _fetch_requests(client, session: AsyncSession, pa: _PaWithRequests) -> list[PrivilegeRequest]:
    async def _fetch() -> list[PrivilegeRequest]:
        statement = (
            select(PrivilegeRequest)
            .where(col(PrivilegeRequest.practitioner_id) == pa.practitioner.id)
            .order_by(col(PrivilegeRequest.id))
            .execution_options(populate_existing=True)
        )
        return list((await session.scalars(statement)).all())

    return _run_on_app_event_loop(client, _fetch)


def _fetch_event_types(client, session: AsyncSession, aggregate_type: str, ids: list) -> list:
    async def _fetch() -> list:
        statement = (
            select(DomainEvent.type)
            .where(
                col(DomainEvent.aggregate_type) == aggregate_type,
                col(DomainEvent.aggregate_id).in_(ids),
            )
            .order_by(col(DomainEvent.id))
        )
        return list((await session.scalars(statement)).all())

    return _run_on_app_event_loop(client, _fetch)


def test_paying_for_two_requests_returns_201_with_the_payment_page_for_both_state_fees(
    client, route_db_session, pa_auth_header, pa
):
    response = _start_checkout(client, pa_auth_header, pa)

    [transaction] = _fetch_transactions(client, route_db_session, pa)
    body = response.json()['data']
    assert (response.status_code, body) == (
        201,
        {
            'transaction_id': str(transaction.public_id),
            'amount_cents': _OKLAHOMA_FEE_CENTS + _MISSOURI_FEE_CENTS,
            'checkout_url': f'{TEST_SETTINGS.stripe_api_url}/pay/{transaction.provider_ref}',
        },
    )


def test_paying_writes_an_initiated_transaction_with_one_line_per_state_fee(
    client, route_db_session, pa_auth_header, pa
):
    _start_checkout(client, pa_auth_header, pa)

    [transaction] = _fetch_transactions(client, route_db_session, pa)
    assert (transaction.status, transaction.amount_cents) == (
        TransactionStatus.INITIATED,
        _OKLAHOMA_FEE_CENTS + _MISSOURI_FEE_CENTS,
    )
    assert _fetch_line_items(client, route_db_session, transaction) == [
        (pa.oklahoma.id, 'OK', FeeType.PRIVILEGE, _OKLAHOMA_FEE_CENTS),
        (pa.missouri.id, 'MO', FeeType.PRIVILEGE, _MISSOURI_FEE_CENTS),
    ]
    assert _fetch_event_types(client, route_db_session, 'transactions', [transaction.id]) == [
        EventType.PAYMENT_INITIATED
    ]


def test_a_commission_fee_above_zero_adds_a_line_for_each_request(
    client, route_db_session, pa_auth_header, pa
):
    _run_on_app_event_loop(client, lambda: _add_privilege_fee(route_db_session, None, 500))

    _start_checkout(client, pa_auth_header, pa)

    [transaction] = _fetch_transactions(client, route_db_session, pa)
    assert _fetch_line_items(client, route_db_session, transaction) == [
        (pa.oklahoma.id, 'OK', FeeType.PRIVILEGE, _OKLAHOMA_FEE_CENTS),
        (pa.oklahoma.id, None, FeeType.PRIVILEGE, 500),
        (pa.missouri.id, 'MO', FeeType.PRIVILEGE, _MISSOURI_FEE_CENTS),
        (pa.missouri.id, None, FeeType.PRIVILEGE, 500),
    ]


def test_paying_for_a_request_that_is_not_the_caller_s_returns_404(
    client, route_db_session, pa_auth_header, pa
):
    async def _make_other_pa_s_request() -> PrivilegeRequest:
        other = await make_practitioner(route_db_session)
        application = await make_eligible_application(route_db_session, other)
        return await make_submitted_request(
            route_db_session,
            application,
            status=PrivilegeRequestStatus.PENDING_PAYMENT,
            submitted_at=None,
        )

    other_request = _run_on_app_event_loop(client, _make_other_pa_s_request)

    response = _start_checkout(client, pa_auth_header, pa, [str(other_request.public_id)])

    assert (response.status_code, response.json()) == (
        404,
        {'code': 'NOT_FOUND', 'details': ['No such privilege request']},
    )


def test_paying_for_a_submitted_request_returns_409_and_writes_no_transaction(
    client, route_db_session, pa_auth_header, pa
):
    async def _submit_oklahoma() -> None:
        await route_db_session.execute(
            update(PrivilegeRequest)
            .where(col(PrivilegeRequest.id) == pa.oklahoma.id)
            .values(
                status=PrivilegeRequestStatus.SUBMITTED,
                submitted_at=pa.oklahoma.created_at,
                ql_expires_on_snapshot=date(2027, 12, 31),
            )
        )

    _run_on_app_event_loop(client, _submit_oklahoma)

    response = _start_checkout(client, pa_auth_header, pa)

    assert (response.status_code, response.json()) == (
        409,
        {
            'code': 'INVALID_TRANSITION',
            'details': [
                f'Privilege request {pa.oklahoma.public_id} is submitted, not awaiting payment'
            ],
        },
    )
    assert _fetch_transactions(client, route_db_session, pa) == []


def test_paying_with_no_requests_returns_422(client, pa_auth_header, pa):
    response = _start_checkout(client, pa_auth_header, pa, [])

    assert (response.status_code, response.json()['code']) == (422, 'VALIDATION_ERROR')


def test_paying_again_expires_the_earlier_checkout_at_stripe_and_in_its_transaction(
    client, route_db_session, pa_auth_header, pa, stripe_mock
):
    first = _start_checkout(client, pa_auth_header, pa).json()['data']

    second = _start_checkout(client, pa_auth_header, pa)

    earlier, latest = _fetch_transactions(client, route_db_session, pa)
    earlier_session = stripe_mock.get(
        f'/v1/checkout/sessions/{earlier.provider_ref}',
        headers={'Authorization': f'Bearer {TEST_SETTINGS.stripe_secret_key}'},
    ).json()
    assert second.status_code == 201
    assert (str(earlier.public_id), earlier.status, latest.status) == (
        first['transaction_id'],
        TransactionStatus.EXPIRED,
        TransactionStatus.INITIATED,
    )
    assert earlier_session['status'] == 'expired'
    assert _fetch_event_types(client, route_db_session, 'transactions', [earlier.id]) == [
        EventType.PAYMENT_INITIATED,
        EventType.PAYMENT_EXPIRED,
    ]


def test_paying_again_after_stripe_took_an_unreported_payment_returns_409(
    client, route_db_session, pa_auth_header, pa, stripe_mock
):
    first = _start_checkout(client, pa_auth_header, pa).json()['data']
    stripe_mock.post(f'/pay/{_session_id_of(first["checkout_url"])}', data={'action': 'pay'})

    response = _start_checkout(client, pa_auth_header, pa)

    assert (response.status_code, response.json()) == (
        409,
        {
            'code': 'CHECKOUT_ALREADY_PAID',
            'details': [
                'These requests were paid for in another checkout, which is being recorded'
            ],
        },
    )
    assert [t.status for t in _fetch_transactions(client, route_db_session, pa)] == [
        TransactionStatus.INITIATED
    ]


def test_paying_when_stripe_cannot_be_reached_returns_503_and_saves_nothing(
    client, route_db_session, pa_auth_header, pa
):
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
    app.dependency_overrides[get_payment_provider] = lambda: unreachable
    try:
        response = _start_checkout(client, pa_auth_header, pa)
    finally:
        app.dependency_overrides.pop(get_payment_provider)

    assert (response.status_code, response.json()) == (
        503,
        {
            'code': 'PAYMENT_PROVIDER_UNAVAILABLE',
            'details': ['The payment page could not be opened. Try again in a few minutes.'],
        },
    )
    assert _fetch_transactions(client, route_db_session, pa) == []


def _change_state_fees(client, session: AsyncSession, cents_by_state: dict[str, int]) -> None:
    """Put a new privilege fee in force for each state, replacing the one the ``pa`` fixture set."""

    async def _change() -> None:
        for state_code, cents in cents_by_state.items():
            await _add_privilege_fee(session, state_code, cents, date(2021, 1, 1))

    _run_on_app_event_loop(client, _change)


def test_paying_when_every_fee_is_zero_returns_201_with_the_dashboard_and_no_transaction(
    client, route_db_session, pa_auth_header, pa
):
    _change_state_fees(client, route_db_session, {'OK': 0, 'MO': 0})

    response = _start_checkout(client, pa_auth_header, pa)

    assert (response.status_code, response.json()) == (
        201,
        {
            'data': {
                'transaction_id': None,
                'amount_cents': 0,
                'checkout_url': f'{TEST_SETTINGS.client_base_url}/dashboard',
            }
        },
    )
    assert _fetch_transactions(client, route_db_session, pa) == []


def test_paying_when_every_fee_is_zero_submits_each_request_with_its_license_expiry(
    client, route_db_session, pa_auth_header, pa
):
    _change_state_fees(client, route_db_session, {'OK': 0, 'MO': 0})

    _start_checkout(client, pa_auth_header, pa)

    requests = _fetch_requests(client, route_db_session, pa)
    assert [(r.status, r.submitted_at is not None, r.ql_expires_on_snapshot) for r in requests] == [
        (PrivilegeRequestStatus.SUBMITTED, True, date(2027, 12, 31)),
        (PrivilegeRequestStatus.SUBMITTED, True, date(2027, 12, 31)),
    ]
    assert _fetch_event_types(
        client, route_db_session, 'privilege_requests', [pa.oklahoma.id, pa.missouri.id]
    ) == [EventType.PRIVILEGE_REQUESTED, EventType.PRIVILEGE_REQUESTED]


def test_paying_a_total_under_stripe_s_50_cent_minimum_returns_422_and_saves_nothing(
    client, route_db_session, pa_auth_header, pa
):
    _change_state_fees(client, route_db_session, {'OK': 25, 'MO': 0})

    response = _start_checkout(client, pa_auth_header, pa)

    assert (response.status_code, response.json()) == (
        422,
        {
            'code': 'CHECKOUT_TOTAL_TOO_SMALL',
            'details': ['The total of 25 cents is less than the 50 cents a card payment can be.'],
        },
    )
    assert _fetch_transactions(client, route_db_session, pa) == []
    assert [r.status for r in _fetch_requests(client, route_db_session, pa)] == [
        PrivilegeRequestStatus.PENDING_PAYMENT,
        PrivilegeRequestStatus.PENDING_PAYMENT,
    ]


def test_paying_when_stripe_refuses_the_call_returns_500_and_saves_nothing(
    client, route_db_session, pa_auth_header, pa
):
    refusing = create_stripe_payments(
        TEST_SETTINGS.model_copy(update={'stripe_secret_key': 'sk_test_wrong'})
    )
    app.dependency_overrides[get_payment_provider] = lambda: refusing
    try:
        response = _start_checkout(client, pa_auth_header, pa)
    finally:
        app.dependency_overrides.pop(get_payment_provider)

    assert (response.status_code, response.json()) == (
        500,
        {'code': 'INTERNAL_ERROR', 'details': ['Internal server error']},
    )
    assert _fetch_transactions(client, route_db_session, pa) == []


def test_a_paid_event_submits_each_request_with_its_license_expiry_and_records_the_payment(
    client, route_db_session, pa_auth_header, pa, stripe_mock
):
    checkout = _start_checkout(client, pa_auth_header, pa).json()['data']

    response = _pay_and_deliver(client, stripe_mock, _session_id_of(checkout['checkout_url']))

    [transaction] = _fetch_transactions(client, route_db_session, pa)
    requests = _fetch_requests(client, route_db_session, pa)
    assert (response.status_code, response.json()) == (200, {'data': {'recorded': True}})
    assert transaction.status == TransactionStatus.PAID
    assert [(r.status, r.submitted_at, r.ql_expires_on_snapshot) for r in requests] == [
        (PrivilegeRequestStatus.SUBMITTED, transaction.paid_at, date(2027, 12, 31)),
        (PrivilegeRequestStatus.SUBMITTED, transaction.paid_at, date(2027, 12, 31)),
    ]
    assert _fetch_event_types(
        client, route_db_session, 'privilege_requests', [pa.oklahoma.id, pa.missouri.id]
    ) == [EventType.PRIVILEGE_REQUESTED, EventType.PRIVILEGE_REQUESTED]
    assert _fetch_event_types(client, route_db_session, 'transactions', [transaction.id]) == [
        EventType.PAYMENT_INITIATED,
        EventType.PAYMENT_PAID,
    ]


def test_a_paid_event_keeps_the_license_expiry_a_request_already_recorded(
    client, route_db_session, pa_auth_header, pa, stripe_mock
):
    async def _record_expiry_on_oklahoma() -> None:
        await route_db_session.execute(
            update(PrivilegeRequest)
            .where(col(PrivilegeRequest.id) == pa.oklahoma.id)
            .values(ql_expires_on_snapshot=date(2027, 6, 30))
        )

    _run_on_app_event_loop(client, _record_expiry_on_oklahoma)
    checkout = _start_checkout(client, pa_auth_header, pa).json()['data']

    _pay_and_deliver(client, stripe_mock, _session_id_of(checkout['checkout_url']))

    oklahoma, missouri = _fetch_requests(client, route_db_session, pa)
    assert (oklahoma.ql_expires_on_snapshot, missouri.ql_expires_on_snapshot) == (
        date(2027, 6, 30),
        date(2027, 12, 31),
    )


def test_an_expired_event_leaves_the_requests_awaiting_payment(
    client, route_db_session, pa_auth_header, pa, stripe_mock
):
    checkout = _start_checkout(client, pa_auth_header, pa).json()['data']
    session_id = _session_id_of(checkout['checkout_url'])
    stripe_mock.post(f'/pay/{session_id}', data={'action': 'expire'})

    response = _deliver_last_event_about(client, stripe_mock, session_id)

    [transaction] = _fetch_transactions(client, route_db_session, pa)
    assert (response.json(), transaction.status) == (
        {'data': {'recorded': True}},
        TransactionStatus.EXPIRED,
    )
    assert [r.status for r in _fetch_requests(client, route_db_session, pa)] == [
        PrivilegeRequestStatus.PENDING_PAYMENT,
        PrivilegeRequestStatus.PENDING_PAYMENT,
    ]
    assert _fetch_event_types(client, route_db_session, 'transactions', [transaction.id]) == [
        EventType.PAYMENT_INITIATED,
        EventType.PAYMENT_EXPIRED,
    ]


def test_an_event_sent_again_returns_200_and_changes_nothing(
    client, route_db_session, pa_auth_header, pa, stripe_mock
):
    checkout = _start_checkout(client, pa_auth_header, pa).json()['data']
    session_id = _session_id_of(checkout['checkout_url'])
    _pay_and_deliver(client, stripe_mock, session_id)

    again = _deliver_last_event_about(client, stripe_mock, session_id)

    [transaction] = _fetch_transactions(client, route_db_session, pa)
    assert (again.status_code, again.json()) == (200, {'data': {'recorded': False}})
    assert _fetch_event_types(client, route_db_session, 'transactions', [transaction.id]) == [
        EventType.PAYMENT_INITIATED,
        EventType.PAYMENT_PAID,
    ]


def test_an_event_with_a_signature_that_does_not_check_returns_400_and_changes_nothing(
    client, route_db_session, pa_auth_header, pa, stripe_mock
):
    checkout = _start_checkout(client, pa_auth_header, pa).json()['data']
    session_id = _session_id_of(checkout['checkout_url'])
    stripe_mock.post(f'/pay/{session_id}', data={'action': 'pay'})
    delivery = stripe_mock.get('/mock/deliveries').json()['data'][-1]

    response = client.post(
        _WEBHOOK_ENDPOINT,
        content=delivery['payload'].replace('paid', 'unpaid'),
        headers={'Stripe-Signature': delivery['signature']},
    )

    assert (response.status_code, response.json()) == (
        400,
        {
            'code': 'INVALID_SIGNATURE',
            'details': ['Stripe event rejected: SignatureVerificationError.'],
        },
    )
    assert [t.status for t in _fetch_transactions(client, route_db_session, pa)] == [
        TransactionStatus.INITIATED
    ]


def test_an_event_about_a_checkout_the_api_did_not_start_returns_200_and_changes_nothing(
    client, route_db_session, stripe_mock
):
    created = stripe_mock.post(
        '/v1/checkout/sessions',
        data={
            'line_items[0][price_data][currency]': 'usd',
            'line_items[0][price_data][unit_amount]': '10000',
            'line_items[0][price_data][product_data][name]': 'Elsewhere',
            'client_reference_id': '0f9e8d7c-6b5a-4c3d-2e1f-0a9b8c7d6e5f',
        },
        headers={'Authorization': f'Bearer {TEST_SETTINGS.stripe_secret_key}'},
    ).json()

    response = _pay_and_deliver(client, stripe_mock, created['id'])

    assert (response.status_code, response.json()) == (200, {'data': {'recorded': False}})


def test_an_event_that_reports_neither_payment_nor_expiry_returns_200_and_changes_nothing(
    client, route_db_session, stripe_mock
):
    payload = json.dumps(
        {
            'id': 'evt_test',
            'object': 'event',
            'type': 'checkout.session.async_payment_failed',
            'data': {'object': {'id': 'cs_test_any', 'client_reference_id': None}},
        }
    )
    timestamp = int(time.time())
    digest = hmac.new(
        TEST_SETTINGS.stripe_webhook_secret.encode(),
        f'{timestamp}.{payload}'.encode(),
        hashlib.sha256,
    ).hexdigest()

    response = client.post(
        _WEBHOOK_ENDPOINT,
        content=payload,
        headers={'Stripe-Signature': f't={timestamp},v1={digest}'},
    )

    assert (response.status_code, response.json()) == (200, {'data': {'recorded': False}})


def test_a_paid_event_for_a_request_no_longer_awaiting_payment_leaves_it_and_logs_an_error(
    client, route_db_session, pa_auth_header, pa, stripe_mock, caplog
):
    checkout = _start_checkout(client, pa_auth_header, pa).json()['data']

    async def _withdraw_oklahoma() -> None:
        await route_db_session.execute(
            update(PrivilegeRequest)
            .where(col(PrivilegeRequest.id) == pa.oklahoma.id)
            .values(status=PrivilegeRequestStatus.WITHDRAWN, withdrawn_at=pa.oklahoma.created_at)
        )

    _run_on_app_event_loop(client, _withdraw_oklahoma)
    caplog.set_level(logging.ERROR, logger='licensing_api.checkout')

    _pay_and_deliver(client, stripe_mock, _session_id_of(checkout['checkout_url']))

    [transaction] = _fetch_transactions(client, route_db_session, pa)
    assert transaction.status == TransactionStatus.PAID
    assert [r.status for r in _fetch_requests(client, route_db_session, pa)] == [
        PrivilegeRequestStatus.WITHDRAWN,
        PrivilegeRequestStatus.SUBMITTED,
    ]
    assert [r.getMessage() for r in caplog.records if r.name == 'licensing_api.checkout'] == [
        'Paid for a privilege request not awaiting payment'
    ]


def _list_payments(client, pa_auth_header, pa: _PaWithRequests):
    return client.get(_PAYMENTS_ENDPOINT, headers=pa_auth_header(pa.email))


def test_listing_payments_returns_a_paid_checkout_with_each_fee_it_charged(
    client, route_db_session, pa_auth_header, pa, stripe_mock
):
    _run_on_app_event_loop(client, lambda: _add_privilege_fee(route_db_session, None, 500))
    checkout = _start_checkout(client, pa_auth_header, pa).json()['data']
    _pay_and_deliver(client, stripe_mock, _session_id_of(checkout['checkout_url']))

    response = _list_payments(client, pa_auth_header, pa)

    [transaction] = _fetch_transactions(client, route_db_session, pa)
    assert (response.status_code, response.json()) == (
        200,
        {
            'data': [
                {
                    'transaction_id': str(transaction.public_id),
                    'paid_at': transaction.paid_at.isoformat().replace('+00:00', 'Z'),
                    'amount_cents': _OKLAHOMA_FEE_CENTS + _MISSOURI_FEE_CENTS + 1_000,
                    'fees': [
                        {
                            'privilege_request_id': str(pa.oklahoma.public_id),
                            'remote_state_code': 'OK',
                            'paid_to_state_code': 'OK',
                            'description': 'Oklahoma Compact Privilege fee',
                            'amount_cents': _OKLAHOMA_FEE_CENTS,
                        },
                        {
                            'privilege_request_id': str(pa.oklahoma.public_id),
                            'remote_state_code': 'OK',
                            'paid_to_state_code': None,
                            'description': 'PA Compact Administrative Fee (Oklahoma)',
                            'amount_cents': 500,
                        },
                        {
                            'privilege_request_id': str(pa.missouri.public_id),
                            'remote_state_code': 'MO',
                            'paid_to_state_code': 'MO',
                            'description': 'Missouri Compact Privilege fee',
                            'amount_cents': _MISSOURI_FEE_CENTS,
                        },
                        {
                            'privilege_request_id': str(pa.missouri.public_id),
                            'remote_state_code': 'MO',
                            'paid_to_state_code': None,
                            'description': 'PA Compact Administrative Fee (Missouri)',
                            'amount_cents': 500,
                        },
                    ],
                }
            ],
            'page': {'number': 1, 'size': 25, 'total': 1},
        },
    )


def test_listing_payments_leaves_out_checkouts_that_were_not_paid(
    client, pa_auth_header, pa, stripe_mock
):
    expired = _start_checkout(client, pa_auth_header, pa).json()['data']
    _start_checkout(client, pa_auth_header, pa)

    response = _list_payments(client, pa_auth_header, pa)

    assert (
        stripe_mock.get(
            f'/v1/checkout/sessions/{_session_id_of(expired["checkout_url"])}',
            headers={'Authorization': f'Bearer {TEST_SETTINGS.stripe_secret_key}'},
        ).json()['status']
        == 'expired'
    )
    assert response.json() == {'data': [], 'page': {'number': 1, 'size': 25, 'total': 0}}


def test_listing_payments_leaves_out_another_pa_s_payments(
    client, route_db_session, pa_auth_header, pa, stripe_mock
):
    checkout = _start_checkout(client, pa_auth_header, pa).json()['data']
    _pay_and_deliver(client, stripe_mock, _session_id_of(checkout['checkout_url']))
    other = _run_on_app_event_loop(client, lambda: make_practitioner(route_db_session))

    async def _email_of_other_pa() -> str:
        return (await route_db_session.get_one(User, other.user_id)).email

    other_email = _run_on_app_event_loop(client, _email_of_other_pa)

    response = client.get(_PAYMENTS_ENDPOINT, headers=pa_auth_header(other_email))

    assert response.json() == {'data': [], 'page': {'number': 1, 'size': 25, 'total': 0}}
