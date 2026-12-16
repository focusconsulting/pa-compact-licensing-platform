"""The Stripe client, against the local Stripe mock (engineering/mocks/stripe): Checkout Sessions, and the signed events the mock sends when a session is paid or expires."""

import hashlib
import hmac
import json
import logging
import time
import uuid
from collections.abc import AsyncGenerator

import httpx
import pytest
import stripe

from licensing_api.payments import CheckoutLine
from licensing_api.stripe_payments import (
    StripePayments,
    StripePaymentsError,
    create_stripe_payments,
)
from tests.conftest import TEST_SETTINGS

_PA_EMAIL = 'jordan.pa@example.org'
_SUCCESS_URL = 'http://localhost:3000/payments/done?session={CHECKOUT_SESSION_ID}'
_CANCEL_URL = 'http://localhost:3000/payments/cancelled'
# The mock approves a total ending in .00 and declines one ending in .99.
_APPROVED_LINES = [
    CheckoutLine('Colorado privilege fee', 10_000),
    CheckoutLine('PA Compact fee', 5_000),
]
_DECLINED_LINES = [CheckoutLine('Colorado privilege fee', 14_999)]


@pytest.fixture
async def stripe_payments() -> AsyncGenerator[StripePayments]:
    payments = create_stripe_payments(TEST_SETTINGS)
    yield payments
    await payments.aclose()


@pytest.fixture
async def stripe_mock() -> AsyncGenerator[httpx.AsyncClient]:
    """The mock's payment page and its list of the events it sent, which a test uses as the PA's browser would."""
    async with httpx.AsyncClient(base_url=TEST_SETTINGS.stripe_api_url) as client:
        yield client


async def _create_session(payments: StripePayments, lines: list[CheckoutLine]):
    return await payments.create_checkout_session(
        lines=lines,
        reference=str(uuid.uuid4()),
        customer_email=_PA_EMAIL,
        success_url=_SUCCESS_URL,
        cancel_url=_CANCEL_URL,
        idempotency_key=str(uuid.uuid4()),
    )


async def _get_event_sent_about(mock: httpx.AsyncClient, session_id: str) -> tuple[bytes, str]:
    """Return the body and signature of the last event the mock sent about this session."""
    deliveries = (await mock.get('/mock/deliveries')).json()['data']
    delivery = next(
        d
        for d in reversed(deliveries)
        if json.loads(d['payload'])['data']['object']['id'] == session_id
    )
    return delivery['payload'].encode(), delivery['signature']


def _sign(payload: bytes, timestamp: int) -> str:
    digest = hmac.new(
        TEST_SETTINGS.stripe_webhook_secret.encode(),
        f'{timestamp}.'.encode() + payload,
        hashlib.sha256,
    ).hexdigest()
    return f't={timestamp},v1={digest}'


async def test_create_checkout_session_returns_an_open_unpaid_session_for_the_total_of_the_fees(
    stripe_payments,
):
    session = await _create_session(stripe_payments, _APPROVED_LINES)

    assert (
        session.status,
        session.payment_status,
        session.amount_total,
        session.currency,
        session.customer_email,
        session.url,
    ) == (
        'open',
        'unpaid',
        15_000,
        'usd',
        _PA_EMAIL,
        f'{TEST_SETTINGS.stripe_api_url}/pay/{session.id}',
    )


async def test_create_checkout_session_with_a_used_idempotency_key_returns_the_first_session(
    stripe_payments,
):
    arguments = {
        'lines': _APPROVED_LINES,
        'reference': str(uuid.uuid4()),
        'customer_email': _PA_EMAIL,
        'success_url': _SUCCESS_URL,
        'cancel_url': _CANCEL_URL,
        'idempotency_key': str(uuid.uuid4()),
    }

    first = await stripe_payments.create_checkout_session(**arguments)
    second = await stripe_payments.create_checkout_session(**arguments)

    assert second.id == first.id


async def test_get_checkout_session_returns_the_session_with_its_reference(stripe_payments):
    created = await _create_session(stripe_payments, _APPROVED_LINES)

    fetched = await stripe_payments.get_checkout_session(created.id)

    assert fetched is not None
    assert (fetched.id, fetched.client_reference_id) == (created.id, created.client_reference_id)


async def test_get_checkout_session_returns_none_for_an_id_stripe_does_not_know(stripe_payments):
    assert await stripe_payments.get_checkout_session('cs_test_unknown') is None


async def test_a_call_with_a_key_stripe_refuses_raises_stripe_payments_error_with_401():
    payments = create_stripe_payments(
        TEST_SETTINGS.model_copy(update={'stripe_secret_key': 'sk_test_wrong'})
    )

    with pytest.raises(StripePaymentsError) as raised:
        await _create_session(payments, _APPROVED_LINES)

    await payments.aclose()
    assert raised.value.status_code == 401


async def test_a_call_that_cannot_reach_stripe_raises_stripe_payments_error_with_no_status():
    http_client = stripe.HTTPXClient(timeout=1)
    client = stripe.StripeClient(
        TEST_SETTINGS.stripe_secret_key,
        base_addresses={'api': 'http://localhost:1'},
        http_client=http_client,
    )
    payments = StripePayments(client, http_client, TEST_SETTINGS.stripe_webhook_secret)

    with pytest.raises(StripePaymentsError) as raised:
        await payments.get_checkout_session('cs_test_any')

    await payments.aclose()
    assert raised.value.status_code is None


async def test_paying_a_total_ending_in_00_sends_a_signed_completed_event_for_the_paid_session(
    stripe_payments, stripe_mock
):
    session = await _create_session(stripe_payments, _APPROVED_LINES)

    page = await stripe_mock.post(f'/pay/{session.id}', data={'action': 'pay'})
    event = stripe_payments.read_event(*await _get_event_sent_about(stripe_mock, session.id))

    assert (page.status_code, page.headers['location']) == (
        303,
        _SUCCESS_URL.replace('{CHECKOUT_SESSION_ID}', session.id),
    )
    paid = event.data.object
    assert (event.type, paid['id'], paid['status'], paid['payment_status']) == (
        'checkout.session.completed',
        session.id,
        'complete',
        'paid',
    )


async def test_paying_a_total_ending_in_99_is_declined_and_sends_no_event(
    stripe_payments, stripe_mock
):
    session = await _create_session(stripe_payments, _DECLINED_LINES)

    page = await stripe_mock.post(f'/pay/{session.id}', data={'action': 'pay'})
    deliveries = (await stripe_mock.get('/mock/deliveries')).json()['data']
    fetched = await stripe_payments.get_checkout_session(session.id)

    assert page.status_code == 402 and 'Your card was declined.' in page.text
    assert not any(session.id in d['payload'] for d in deliveries)
    assert fetched is not None and (fetched.status, fetched.payment_status) == ('open', 'unpaid')


async def test_letting_a_session_expire_sends_a_signed_expired_event(stripe_payments, stripe_mock):
    session = await _create_session(stripe_payments, _APPROVED_LINES)

    await stripe_mock.post(f'/pay/{session.id}', data={'action': 'expire'})
    event = stripe_payments.read_event(*await _get_event_sent_about(stripe_mock, session.id))

    assert (event.type, event.data.object['status']) == ('checkout.session.expired', 'expired')


def test_read_event_rejects_a_body_changed_after_it_was_signed(stripe_payments):
    signature = _sign(b'{"id": "evt_signed"}', int(time.time()))

    with pytest.raises(StripePaymentsError, match='SignatureVerificationError'):
        stripe_payments.read_event(b'{"id": "evt_changed"}', signature)


def test_read_event_rejects_an_event_signed_more_than_five_minutes_ago(stripe_payments):
    payload = b'{"id": "evt_signed_long_ago"}'

    with pytest.raises(StripePaymentsError, match='SignatureVerificationError'):
        stripe_payments.read_event(payload, _sign(payload, int(time.time()) - 301))


def test_read_event_rejects_a_signed_body_that_is_not_json(stripe_payments):
    payload = b'not json'

    with pytest.raises(StripePaymentsError, match='JSONDecodeError'):
        stripe_payments.read_event(payload, _sign(payload, int(time.time())))


async def test_each_call_is_logged_with_its_operation_outcome_and_duration_but_not_the_email(
    stripe_payments, caplog
):
    caplog.set_level(logging.INFO, logger='licensing_api.stripe_payments')

    await _create_session(stripe_payments, _APPROVED_LINES)
    await stripe_payments.get_checkout_session('cs_test_unknown')

    # The Stripe library's own records are left out: logging_config.py raises its level in the API.
    records = [r for r in caplog.records if r.name == 'licensing_api.stripe_payments']
    calls = [(r.__dict__['operation'], r.__dict__['outcome']) for r in records]
    assert calls == [('create_checkout_session', 'ok'), ('get_checkout_session', 'missing')]
    assert all(isinstance(r.__dict__['duration_ms'], int) for r in records)
    assert not any(_PA_EMAIL in r.getMessage() or _PA_EMAIL in str(r.__dict__) for r in records)
