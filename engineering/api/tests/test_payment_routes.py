"""Paying for privilege requests: the checkout route and Stripe's events, against the local Stripe mock."""

import hashlib
import hmac
import json
import logging
import time
from collections.abc import Generator
from dataclasses import dataclass
from datetime import date

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.__main__ import app
from licensing_api.dependencies import get_payment_provider
from licensing_api.repo.domain_event import EventType
from licensing_api.repo.fee import FeeType
from licensing_api.repo.practitioner import Practitioner
from licensing_api.repo.privilege_request import PrivilegeRequest, PrivilegeRequestStatus
from licensing_api.repo.transaction import Transaction, TransactionLineItem, TransactionStatus
from licensing_api.stripe_payments import create_stripe_payments
from tests.conftest import TEST_SETTINGS, AuthHeaderBuilder
from tests.factories import (
    make_eligible_application,
    make_pa_with_sign_in_email,
    make_practitioner,
    make_privilege_fee,
    make_submitted_request,
)
from tests.route_helpers import (
    fetch_event_types_about_records_on_app_event_loop,
    fetch_privilege_requests_of_practitioner,
    make_pa_with_sign_in_email_on_app_event_loop,
    run_on_app_event_loop,
)

_CHECKOUT_ENDPOINT = '/api/me/payments/checkout'
_STRIPE_WEBHOOK_ENDPOINT = '/api/webhooks/stripe'
_TRANSACTIONS_ENDPOINT = '/api/me/transactions'
_OKLAHOMA_FEE_CENTS = 10_000
_MISSOURI_FEE_CENTS = 12_500
# The fee the Commission charges on each privilege, in the tests that set one.
_COMMISSION_FEE_CENTS = 500
# The day the fees these tests insert take effect, which is before any day the tests run.
_FEES_EFFECTIVE_FROM = date(2020, 1, 1)


@dataclass(frozen=True)
class _PaWithRequests:
    """A PA with two privilege requests awaiting payment, to Oklahoma and to Missouri."""

    email: str
    practitioner: Practitioner
    ok_request: PrivilegeRequest
    mo_request: PrivilegeRequest

    @property
    def request_public_ids(self) -> list[str]:
        return [str(self.ok_request.public_id), str(self.mo_request.public_id)]


@pytest.fixture
def pa(client: TestClient, route_db_session: AsyncSession) -> _PaWithRequests:
    """Insert each state's privilege fee, and an eligible PA with requests to Oklahoma and Missouri awaiting payment. The PA's Kansas license expires on 2027-12-31."""

    async def _make_pa_with_requests_awaiting_payment() -> _PaWithRequests:
        await make_privilege_fee(route_db_session, 'OK', _OKLAHOMA_FEE_CENTS, _FEES_EFFECTIVE_FROM)
        await make_privilege_fee(route_db_session, 'MO', _MISSOURI_FEE_CENTS, _FEES_EFFECTIVE_FROM)
        email, practitioner = await make_pa_with_sign_in_email(route_db_session)
        application = await make_eligible_application(route_db_session, practitioner)
        awaiting_payment = {
            'status': PrivilegeRequestStatus.PENDING_PAYMENT,
            'submitted_at': None,
            'ql_expires_on_snapshot': None,
        }
        ok_request = await make_submitted_request(
            route_db_session, application, remote_state_code='OK', **awaiting_payment
        )
        mo_request = await make_submitted_request(
            route_db_session, application, remote_state_code='MO', **awaiting_payment
        )
        return _PaWithRequests(email, practitioner, ok_request, mo_request)

    return run_on_app_event_loop(client, _make_pa_with_requests_awaiting_payment)


@pytest.fixture
def stripe_mock() -> Generator[httpx.Client]:
    """An HTTP client for the local Stripe mock. A test uses it to pay on the mock's payment page, as the PA's browser would, and to read the events the mock sent, as Stripe would send them."""
    with httpx.Client(base_url=TEST_SETTINGS.stripe_api_url) as stripe_mock_client:
        yield stripe_mock_client


def _start_checkout(
    client: TestClient,
    pa_auth_header: AuthHeaderBuilder,
    pa: _PaWithRequests,
    request_public_ids: list[str] | None = None,
) -> httpx.Response:
    """Start a checkout as ``pa`` for ``request_public_ids``, or for both of the PA's requests when none are given."""
    return client.post(
        _CHECKOUT_ENDPOINT,
        json={
            'privilege_request_ids': pa.request_public_ids
            if request_public_ids is None
            else request_public_ids
        },
        headers=pa_auth_header(pa.email),
    )


def _get_stripe_session_id_from_checkout_url(checkout_url: str) -> str:
    """Return the ID of the Stripe checkout session, which is the last part of its payment page's URL."""
    return checkout_url.rsplit('/', 1)[1]


def _deliver_last_stripe_event_about_session(
    client: TestClient, stripe_mock: httpx.Client, session_id: str
) -> httpx.Response:
    """Post the API the last event the mock sent about the checkout session, as Stripe would."""
    deliveries = stripe_mock.get('/mock/deliveries').json()['data']
    delivery = next(
        delivery
        for delivery in reversed(deliveries)
        if json.loads(delivery['payload'])['data']['object']['id'] == session_id
    )
    return client.post(
        _STRIPE_WEBHOOK_ENDPOINT,
        content=delivery['payload'],
        headers={'Stripe-Signature': delivery['signature'], 'Content-Type': 'application/json'},
    )


def _pay_on_stripe_and_deliver_the_event(
    client: TestClient, stripe_mock: httpx.Client, session_id: str
) -> httpx.Response:
    """Pay for the checkout session on the mock's payment page, then post the API the event the mock sent about it."""
    stripe_mock.post(f'/pay/{session_id}', data={'action': 'pay'})
    return _deliver_last_stripe_event_about_session(client, stripe_mock, session_id)


def _fetch_transactions_of_pa(
    client: TestClient, session: AsyncSession, pa: _PaWithRequests
) -> list[Transaction]:
    """Return the PA's transactions as the database holds them now, oldest first."""

    async def _fetch_transactions() -> list[Transaction]:
        statement = (
            select(Transaction)
            .where(col(Transaction.practitioner_id) == pa.practitioner.id)
            .order_by(col(Transaction.id))
            .execution_options(populate_existing=True)
        )
        return list((await session.scalars(statement)).all())

    return run_on_app_event_loop(client, _fetch_transactions)


def _fetch_line_items_of_transaction(
    client: TestClient, session: AsyncSession, transaction: Transaction
) -> list[tuple[int, str | None, str, int]]:
    """Return ``(privilege request ID, state code, fee type, amount in cents)`` for each line of the transaction, in the order they were written. A state code of None is a fee paid to the Commission."""

    async def _fetch_line_items() -> list[tuple[int, str | None, str, int]]:
        statement = (
            select(TransactionLineItem)
            .where(col(TransactionLineItem.transaction_id) == transaction.id)
            .order_by(col(TransactionLineItem.id))
        )
        return [
            (line.privilege_request_id, line.state_code, line.fee_type, line.amount_cents)
            for line in (await session.scalars(statement)).all()
        ]

    return run_on_app_event_loop(client, _fetch_line_items)


def test_paying_for_two_requests_returns_201_with_the_payment_page_for_both_state_fees(
    client, route_db_session, pa_auth_header, pa
):
    response = _start_checkout(client, pa_auth_header, pa)

    [transaction] = _fetch_transactions_of_pa(client, route_db_session, pa)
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

    [transaction] = _fetch_transactions_of_pa(client, route_db_session, pa)
    assert (transaction.status, transaction.amount_cents) == (
        TransactionStatus.INITIATED,
        _OKLAHOMA_FEE_CENTS + _MISSOURI_FEE_CENTS,
    )
    assert _fetch_line_items_of_transaction(client, route_db_session, transaction) == [
        (pa.ok_request.id, 'OK', FeeType.PRIVILEGE, _OKLAHOMA_FEE_CENTS),
        (pa.mo_request.id, 'MO', FeeType.PRIVILEGE, _MISSOURI_FEE_CENTS),
    ]
    assert fetch_event_types_about_records_on_app_event_loop(
        client, route_db_session, transaction
    ) == [EventType.PAYMENT_INITIATED]


def test_a_commission_fee_above_zero_adds_a_line_for_each_request(
    client, route_db_session, pa_auth_header, pa
):
    run_on_app_event_loop(
        client,
        lambda: make_privilege_fee(
            route_db_session, None, _COMMISSION_FEE_CENTS, _FEES_EFFECTIVE_FROM
        ),
    )

    _start_checkout(client, pa_auth_header, pa)

    [transaction] = _fetch_transactions_of_pa(client, route_db_session, pa)
    assert _fetch_line_items_of_transaction(client, route_db_session, transaction) == [
        (pa.ok_request.id, 'OK', FeeType.PRIVILEGE, _OKLAHOMA_FEE_CENTS),
        (pa.ok_request.id, None, FeeType.PRIVILEGE, _COMMISSION_FEE_CENTS),
        (pa.mo_request.id, 'MO', FeeType.PRIVILEGE, _MISSOURI_FEE_CENTS),
        (pa.mo_request.id, None, FeeType.PRIVILEGE, _COMMISSION_FEE_CENTS),
    ]


def test_paying_for_another_pas_request_returns_404(client, route_db_session, pa_auth_header, pa):
    async def _make_other_pas_request_awaiting_payment() -> PrivilegeRequest:
        other_pa = await make_practitioner(route_db_session)
        application = await make_eligible_application(route_db_session, other_pa)
        return await make_submitted_request(
            route_db_session,
            application,
            status=PrivilegeRequestStatus.PENDING_PAYMENT,
            submitted_at=None,
        )

    other_pas_request = run_on_app_event_loop(client, _make_other_pas_request_awaiting_payment)

    response = _start_checkout(client, pa_auth_header, pa, [str(other_pas_request.public_id)])

    assert (response.status_code, response.json()) == (
        404,
        {'code': 'NOT_FOUND', 'details': ['No such privilege request']},
    )


def test_paying_for_a_submitted_request_returns_409_and_writes_no_transaction(
    client, route_db_session, pa_auth_header, pa
):
    async def _mark_ok_request_as_submitted() -> None:
        await route_db_session.execute(
            update(PrivilegeRequest)
            .where(col(PrivilegeRequest.id) == pa.ok_request.id)
            .values(
                status=PrivilegeRequestStatus.SUBMITTED,
                submitted_at=pa.ok_request.created_at,
                ql_expires_on_snapshot=date(2027, 12, 31),
            )
        )

    run_on_app_event_loop(client, _mark_ok_request_as_submitted)

    response = _start_checkout(client, pa_auth_header, pa)

    assert (response.status_code, response.json()) == (
        409,
        {
            'code': 'INVALID_TRANSITION',
            'details': [
                f'Privilege request {pa.ok_request.public_id} is submitted, not awaiting payment'
            ],
        },
    )
    assert _fetch_transactions_of_pa(client, route_db_session, pa) == []


def test_paying_with_no_requests_returns_422(client, pa_auth_header, pa):
    response = _start_checkout(client, pa_auth_header, pa, [])

    assert (response.status_code, response.json()) == (
        422,
        {
            'code': 'VALIDATION_ERROR',
            'details': [
                'body.privilege_request_ids: List should have at least 1 item after validation, not 0'
            ],
        },
    )


def test_paying_again_expires_the_earlier_checkout_at_stripe_and_in_its_transaction(
    client, route_db_session, pa_auth_header, pa, stripe_mock
):
    first_checkout = _start_checkout(client, pa_auth_header, pa).json()['data']

    second_response = _start_checkout(client, pa_auth_header, pa)

    earlier_transaction, latest_transaction = _fetch_transactions_of_pa(
        client, route_db_session, pa
    )
    # ``provider_ref`` is the ID of the transaction's checkout session at Stripe.
    earlier_stripe_session = stripe_mock.get(
        f'/v1/checkout/sessions/{earlier_transaction.provider_ref}',
        headers={'Authorization': f'Bearer {TEST_SETTINGS.stripe_secret_key}'},
    ).json()
    assert second_response.status_code == 201
    assert (
        str(earlier_transaction.public_id),
        earlier_transaction.status,
        latest_transaction.status,
    ) == (
        first_checkout['transaction_id'],
        TransactionStatus.EXPIRED,
        TransactionStatus.INITIATED,
    )
    assert earlier_stripe_session['status'] == 'expired'
    assert fetch_event_types_about_records_on_app_event_loop(
        client, route_db_session, earlier_transaction
    ) == [
        EventType.PAYMENT_INITIATED,
        EventType.PAYMENT_EXPIRED,
    ]


def test_paying_again_after_stripe_took_an_unreported_payment_returns_409(
    client, route_db_session, pa_auth_header, pa, stripe_mock
):
    # The PA pays on Stripe's page, but the event that reports the payment has not reached the API.
    first_checkout = _start_checkout(client, pa_auth_header, pa).json()['data']
    stripe_mock.post(
        f'/pay/{_get_stripe_session_id_from_checkout_url(first_checkout["checkout_url"])}',
        data={'action': 'pay'},
    )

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
    assert [
        transaction.status
        for transaction in _fetch_transactions_of_pa(client, route_db_session, pa)
    ] == [TransactionStatus.INITIATED]


def test_paying_when_stripe_cannot_be_reached_returns_503_and_saves_nothing(
    client, route_db_session, pa_auth_header, pa, stripe_payments_that_cannot_reach_stripe
):
    app.dependency_overrides[get_payment_provider] = lambda: (
        stripe_payments_that_cannot_reach_stripe
    )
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
    assert _fetch_transactions_of_pa(client, route_db_session, pa) == []


def _set_state_privilege_fees(
    client: TestClient, session: AsyncSession, fee_cents_by_state_code: dict[str, int]
) -> None:
    """Put a new privilege fee in force for each state from 2021-01-01, which is later than ``_FEES_EFFECTIVE_FROM``, so it replaces the fee the ``pa`` fixture set."""

    async def _insert_later_privilege_fees() -> None:
        for state_code, fee_cents in fee_cents_by_state_code.items():
            await make_privilege_fee(session, state_code, fee_cents, date(2021, 1, 1))

    run_on_app_event_loop(client, _insert_later_privilege_fees)


def test_paying_when_every_fee_is_zero_returns_201_with_the_dashboard_and_no_transaction(
    client, route_db_session, pa_auth_header, pa
):
    _set_state_privilege_fees(client, route_db_session, {'OK': 0, 'MO': 0})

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
    assert _fetch_transactions_of_pa(client, route_db_session, pa) == []


def test_paying_when_every_fee_is_zero_submits_each_request_with_its_license_expiry(
    client, route_db_session, pa_auth_header, pa
):
    _set_state_privilege_fees(client, route_db_session, {'OK': 0, 'MO': 0})

    _start_checkout(client, pa_auth_header, pa)

    requests = fetch_privilege_requests_of_practitioner(client, route_db_session, pa.practitioner)
    # 2027-12-31 is the expiry of the PA's Kansas license, which the ``pa`` fixture sets.
    assert [
        (request.status, request.submitted_at is not None, request.ql_expires_on_snapshot)
        for request in requests
    ] == [
        (PrivilegeRequestStatus.SUBMITTED, True, date(2027, 12, 31)),
        (PrivilegeRequestStatus.SUBMITTED, True, date(2027, 12, 31)),
    ]
    assert fetch_event_types_about_records_on_app_event_loop(
        client, route_db_session, pa.ok_request, pa.mo_request
    ) == [EventType.PRIVILEGE_REQUESTED, EventType.PRIVILEGE_REQUESTED]


def test_paying_a_total_under_stripes_50_cent_minimum_returns_422_and_saves_nothing(
    client, route_db_session, pa_auth_header, pa
):
    _set_state_privilege_fees(client, route_db_session, {'OK': 25, 'MO': 0})

    response = _start_checkout(client, pa_auth_header, pa)

    assert (response.status_code, response.json()) == (
        422,
        {
            'code': 'CHECKOUT_TOTAL_TOO_SMALL',
            'details': ['The total of 25 cents is less than the 50 cents a card payment can be.'],
        },
    )
    assert _fetch_transactions_of_pa(client, route_db_session, pa) == []
    assert [
        request.status
        for request in fetch_privilege_requests_of_practitioner(
            client, route_db_session, pa.practitioner
        )
    ] == [
        PrivilegeRequestStatus.PENDING_PAYMENT,
        PrivilegeRequestStatus.PENDING_PAYMENT,
    ]


def test_paying_when_stripe_refuses_the_call_returns_500_and_saves_nothing(
    client, route_db_session, pa_auth_header, pa
):
    stripe_with_a_wrong_secret_key = create_stripe_payments(
        TEST_SETTINGS.model_copy(update={'stripe_secret_key': 'sk_test_wrong'})
    )
    app.dependency_overrides[get_payment_provider] = lambda: stripe_with_a_wrong_secret_key
    try:
        response = _start_checkout(client, pa_auth_header, pa)
    finally:
        app.dependency_overrides.pop(get_payment_provider)

    assert (response.status_code, response.json()) == (
        500,
        {'code': 'INTERNAL_ERROR', 'details': ['Internal server error']},
    )
    assert _fetch_transactions_of_pa(client, route_db_session, pa) == []


def test_a_paid_event_returns_200_and_marks_the_transaction_as_paid(
    client, route_db_session, pa_auth_header, pa, stripe_mock
):
    checkout = _start_checkout(client, pa_auth_header, pa).json()['data']

    response = _pay_on_stripe_and_deliver_the_event(
        client, stripe_mock, _get_stripe_session_id_from_checkout_url(checkout['checkout_url'])
    )

    [transaction] = _fetch_transactions_of_pa(client, route_db_session, pa)
    assert (response.status_code, response.json()) == (200, {'data': {'recorded': True}})
    assert transaction.status == TransactionStatus.PAID
    assert fetch_event_types_about_records_on_app_event_loop(
        client, route_db_session, transaction
    ) == [
        EventType.PAYMENT_INITIATED,
        EventType.PAYMENT_PAID,
    ]


def test_a_paid_event_submits_each_request_at_the_time_of_payment_with_its_license_expiry(
    client, route_db_session, pa_auth_header, pa, stripe_mock
):
    checkout = _start_checkout(client, pa_auth_header, pa).json()['data']

    _pay_on_stripe_and_deliver_the_event(
        client, stripe_mock, _get_stripe_session_id_from_checkout_url(checkout['checkout_url'])
    )

    [transaction] = _fetch_transactions_of_pa(client, route_db_session, pa)
    requests = fetch_privilege_requests_of_practitioner(client, route_db_session, pa.practitioner)
    # 2027-12-31 is the expiry of the PA's Kansas license, which the ``pa`` fixture sets.
    assert [
        (request.status, request.submitted_at, request.ql_expires_on_snapshot)
        for request in requests
    ] == [
        (PrivilegeRequestStatus.SUBMITTED, transaction.paid_at, date(2027, 12, 31)),
        (PrivilegeRequestStatus.SUBMITTED, transaction.paid_at, date(2027, 12, 31)),
    ]
    assert fetch_event_types_about_records_on_app_event_loop(
        client, route_db_session, pa.ok_request, pa.mo_request
    ) == [EventType.PRIVILEGE_REQUESTED, EventType.PRIVILEGE_REQUESTED]


def test_a_paid_event_keeps_the_license_expiry_a_request_already_recorded(
    client, route_db_session, pa_auth_header, pa, stripe_mock
):
    async def _set_license_expiry_on_ok_request() -> None:
        await route_db_session.execute(
            update(PrivilegeRequest)
            .where(col(PrivilegeRequest.id) == pa.ok_request.id)
            .values(ql_expires_on_snapshot=date(2027, 6, 30))
        )

    run_on_app_event_loop(client, _set_license_expiry_on_ok_request)
    checkout = _start_checkout(client, pa_auth_header, pa).json()['data']

    _pay_on_stripe_and_deliver_the_event(
        client, stripe_mock, _get_stripe_session_id_from_checkout_url(checkout['checkout_url'])
    )

    mo_request, ok_request = fetch_privilege_requests_of_practitioner(
        client, route_db_session, pa.practitioner
    )
    assert (ok_request.ql_expires_on_snapshot, mo_request.ql_expires_on_snapshot) == (
        date(2027, 6, 30),
        date(2027, 12, 31),
    )


def test_an_expired_event_marks_the_transaction_as_expired_and_leaves_the_requests_awaiting_payment(
    client, route_db_session, pa_auth_header, pa, stripe_mock
):
    checkout = _start_checkout(client, pa_auth_header, pa).json()['data']
    session_id = _get_stripe_session_id_from_checkout_url(checkout['checkout_url'])
    stripe_mock.post(f'/pay/{session_id}', data={'action': 'expire'})

    response = _deliver_last_stripe_event_about_session(client, stripe_mock, session_id)

    [transaction] = _fetch_transactions_of_pa(client, route_db_session, pa)
    assert (response.json(), transaction.status) == (
        {'data': {'recorded': True}},
        TransactionStatus.EXPIRED,
    )
    assert [
        request.status
        for request in fetch_privilege_requests_of_practitioner(
            client, route_db_session, pa.practitioner
        )
    ] == [
        PrivilegeRequestStatus.PENDING_PAYMENT,
        PrivilegeRequestStatus.PENDING_PAYMENT,
    ]
    assert fetch_event_types_about_records_on_app_event_loop(
        client, route_db_session, transaction
    ) == [
        EventType.PAYMENT_INITIATED,
        EventType.PAYMENT_EXPIRED,
    ]


def test_an_event_sent_again_returns_200_and_changes_nothing(
    client, route_db_session, pa_auth_header, pa, stripe_mock
):
    checkout = _start_checkout(client, pa_auth_header, pa).json()['data']
    session_id = _get_stripe_session_id_from_checkout_url(checkout['checkout_url'])
    _pay_on_stripe_and_deliver_the_event(client, stripe_mock, session_id)

    second_delivery = _deliver_last_stripe_event_about_session(client, stripe_mock, session_id)

    [transaction] = _fetch_transactions_of_pa(client, route_db_session, pa)
    assert (second_delivery.status_code, second_delivery.json()) == (
        200,
        {'data': {'recorded': False}},
    )
    assert fetch_event_types_about_records_on_app_event_loop(
        client, route_db_session, transaction
    ) == [
        EventType.PAYMENT_INITIATED,
        EventType.PAYMENT_PAID,
    ]


def test_an_event_with_a_signature_that_does_not_check_returns_400_and_changes_nothing(
    client, route_db_session, pa_auth_header, pa, stripe_mock
):
    checkout = _start_checkout(client, pa_auth_header, pa).json()['data']
    session_id = _get_stripe_session_id_from_checkout_url(checkout['checkout_url'])
    stripe_mock.post(f'/pay/{session_id}', data={'action': 'pay'})
    delivery = stripe_mock.get('/mock/deliveries').json()['data'][-1]

    # The payload is changed after the mock signed it, so the signature no longer matches.
    response = client.post(
        _STRIPE_WEBHOOK_ENDPOINT,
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
    assert [
        transaction.status
        for transaction in _fetch_transactions_of_pa(client, route_db_session, pa)
    ] == [TransactionStatus.INITIATED]


def test_an_event_about_a_checkout_the_api_did_not_start_returns_200_and_changes_nothing(
    client, route_db_session, stripe_mock
):
    # The reference is a transaction ID the API never issued.
    session_created_elsewhere = stripe_mock.post(
        '/v1/checkout/sessions',
        data={
            'line_items[0][price_data][currency]': 'usd',
            'line_items[0][price_data][unit_amount]': '10000',
            'line_items[0][price_data][product_data][name]': 'Elsewhere',
            'client_reference_id': '0f9e8d7c-6b5a-4c3d-2e1f-0a9b8c7d6e5f',
        },
        headers={'Authorization': f'Bearer {TEST_SETTINGS.stripe_secret_key}'},
    ).json()

    response = _pay_on_stripe_and_deliver_the_event(
        client, stripe_mock, session_created_elsewhere['id']
    )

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
    # Signed as Stripe signs an event: an HMAC of the time and the payload under the webhook secret.
    timestamp = int(time.time())
    signature = hmac.new(
        TEST_SETTINGS.stripe_webhook_secret.encode(),
        f'{timestamp}.{payload}'.encode(),
        hashlib.sha256,
    ).hexdigest()

    response = client.post(
        _STRIPE_WEBHOOK_ENDPOINT,
        content=payload,
        headers={'Stripe-Signature': f't={timestamp},v1={signature}'},
    )

    assert (response.status_code, response.json()) == (200, {'data': {'recorded': False}})


def test_a_paid_event_for_a_request_no_longer_awaiting_payment_leaves_it_and_logs_an_error(
    client, route_db_session, pa_auth_header, pa, stripe_mock, caplog
):
    checkout = _start_checkout(client, pa_auth_header, pa).json()['data']

    async def _withdraw_ok_request() -> None:
        await route_db_session.execute(
            update(PrivilegeRequest)
            .where(col(PrivilegeRequest.id) == pa.ok_request.id)
            .values(status=PrivilegeRequestStatus.WITHDRAWN, withdrawn_at=pa.ok_request.created_at)
        )

    run_on_app_event_loop(client, _withdraw_ok_request)
    caplog.set_level(logging.ERROR, logger='licensing_api.checkout')

    _pay_on_stripe_and_deliver_the_event(
        client, stripe_mock, _get_stripe_session_id_from_checkout_url(checkout['checkout_url'])
    )

    [transaction] = _fetch_transactions_of_pa(client, route_db_session, pa)
    assert transaction.status == TransactionStatus.PAID
    assert [
        request.status
        for request in fetch_privilege_requests_of_practitioner(
            client, route_db_session, pa.practitioner
        )
    ] == [
        PrivilegeRequestStatus.SUBMITTED,
        PrivilegeRequestStatus.WITHDRAWN,
    ]
    assert [
        record.getMessage() for record in caplog.records if record.name == 'licensing_api.checkout'
    ] == ['Paid for a privilege request not awaiting payment']


def _list_payments(
    client: TestClient, pa_auth_header: AuthHeaderBuilder, pa: _PaWithRequests
) -> httpx.Response:
    return client.get(_TRANSACTIONS_ENDPOINT, headers=pa_auth_header(pa.email))


def test_listing_payments_returns_a_paid_checkout_with_each_fee_it_charged(
    client, route_db_session, pa_auth_header, pa, stripe_mock
):
    run_on_app_event_loop(
        client,
        lambda: make_privilege_fee(
            route_db_session, None, _COMMISSION_FEE_CENTS, _FEES_EFFECTIVE_FROM
        ),
    )
    checkout = _start_checkout(client, pa_auth_header, pa).json()['data']
    _pay_on_stripe_and_deliver_the_event(
        client, stripe_mock, _get_stripe_session_id_from_checkout_url(checkout['checkout_url'])
    )

    response = _list_payments(client, pa_auth_header, pa)

    [transaction] = _fetch_transactions_of_pa(client, route_db_session, pa)
    assert transaction.paid_at is not None
    assert (response.status_code, response.json()) == (
        200,
        {
            'data': [
                {
                    'transaction_id': str(transaction.public_id),
                    'paid_at': transaction.paid_at.isoformat().replace('+00:00', 'Z'),
                    'amount_cents': _OKLAHOMA_FEE_CENTS
                    + _MISSOURI_FEE_CENTS
                    + 2 * _COMMISSION_FEE_CENTS,
                    'fees': [
                        {
                            'privilege_request_id': str(pa.ok_request.public_id),
                            'remote_state_code': 'OK',
                            'paid_to_state_code': 'OK',
                            'description': 'Oklahoma Compact Privilege fee',
                            'amount_cents': _OKLAHOMA_FEE_CENTS,
                        },
                        {
                            'privilege_request_id': str(pa.ok_request.public_id),
                            'remote_state_code': 'OK',
                            'paid_to_state_code': None,
                            'description': 'PA Compact Administrative Fee (Oklahoma)',
                            'amount_cents': _COMMISSION_FEE_CENTS,
                        },
                        {
                            'privilege_request_id': str(pa.mo_request.public_id),
                            'remote_state_code': 'MO',
                            'paid_to_state_code': 'MO',
                            'description': 'Missouri Compact Privilege fee',
                            'amount_cents': _MISSOURI_FEE_CENTS,
                        },
                        {
                            'privilege_request_id': str(pa.mo_request.public_id),
                            'remote_state_code': 'MO',
                            'paid_to_state_code': None,
                            'description': 'PA Compact Administrative Fee (Missouri)',
                            'amount_cents': _COMMISSION_FEE_CENTS,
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
    # Starting a second checkout expires the first, and the second is never paid.
    first_checkout = _start_checkout(client, pa_auth_header, pa).json()['data']
    _start_checkout(client, pa_auth_header, pa)

    response = _list_payments(client, pa_auth_header, pa)

    assert (
        stripe_mock.get(
            f'/v1/checkout/sessions/{_get_stripe_session_id_from_checkout_url(first_checkout["checkout_url"])}',
            headers={'Authorization': f'Bearer {TEST_SETTINGS.stripe_secret_key}'},
        ).json()['status']
        == 'expired'
    )
    assert response.json() == {'data': [], 'page': {'number': 1, 'size': 25, 'total': 0}}


def test_listing_payments_leaves_out_another_pas_payments(
    client, route_db_session, pa_auth_header, pa, stripe_mock
):
    checkout = _start_checkout(client, pa_auth_header, pa).json()['data']
    _pay_on_stripe_and_deliver_the_event(
        client, stripe_mock, _get_stripe_session_id_from_checkout_url(checkout['checkout_url'])
    )
    other_pa_email, _ = make_pa_with_sign_in_email_on_app_event_loop(client, route_db_session)

    response = client.get(_TRANSACTIONS_ENDPOINT, headers=pa_auth_header(other_pa_email))

    assert response.json() == {'data': [], 'page': {'number': 1, 'size': 25, 'total': 0}}
