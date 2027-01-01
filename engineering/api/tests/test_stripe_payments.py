"""The Stripe client, against the local Stripe mock (engineering/mocks/stripe): Checkout Sessions, and the signed events the mock sends when a session is paid or expires."""

import hashlib
import hmac
import json
import logging
import time
import uuid
from collections.abc import AsyncGenerator
from types import SimpleNamespace

import httpx
import pytest
import stripe

from licensing_api.payments import CheckoutLine, InvalidWebhookError, PaymentOutcome
from licensing_api.repo.transaction import TransactionStatus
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
    """Yield a Stripe client that calls the local Stripe mock, and close it after the test."""
    payments = create_stripe_payments(TEST_SETTINGS)
    yield payments
    await payments.aclose()


@pytest.fixture
async def stripe_mock() -> AsyncGenerator[httpx.AsyncClient]:
    """Yield an HTTP client for the mock's own pages: its payment page, which a test posts to as the PA's browser would, and its list of the events it sent."""
    async with httpx.AsyncClient(base_url=TEST_SETTINGS.stripe_api_url) as client:
        yield client


async def _create_checkout(
    payments: StripePayments,
    lines: list[CheckoutLine],
    reference: uuid.UUID | None = None,
    idempotency_key: uuid.UUID | None = None,
):
    """Create a Checkout Session for ``lines`` and return what ``create_checkout`` returns.

    ``reference`` and ``idempotency_key`` are new random IDs when None is given.
    """
    return await payments.create_checkout(
        reference=reference or uuid.uuid4(),
        idempotency_key=idempotency_key or uuid.uuid4(),
        lines=lines,
        customer_email=_PA_EMAIL,
        success_url=_SUCCESS_URL,
        cancel_url=_CANCEL_URL,
    )


async def _fetch_checkout_session(payments: StripePayments, session_id: str):
    """Return the Checkout Session with this ID as Stripe has it now."""
    session = await payments.get_checkout_session(session_id)
    assert session is not None
    return session


async def _get_event_sent_about(mock: httpx.AsyncClient, session_id: str) -> tuple[bytes, str]:
    """Return the body and signature of the last event the mock sent about this session."""
    deliveries = (await mock.get('/mock/deliveries')).json()['data']
    delivery = next(
        d
        for d in reversed(deliveries)
        if json.loads(d['payload'])['data']['object']['id'] == session_id
    )
    return delivery['payload'].encode(), delivery['signature']


def _build_signed_event(event_type: str, session: dict) -> tuple[bytes, str]:
    """Return the body and signature of an event Stripe could send about ``session``."""
    payload = json.dumps(
        {'id': 'evt_test', 'object': 'event', 'type': event_type, 'data': {'object': session}}
    ).encode()
    return payload, _sign_payload(payload, int(time.time()))


def _sign_payload(payload: bytes, timestamp: int) -> str:
    """Return the ``Stripe-Signature`` header Stripe would send with ``payload`` signed at ``timestamp``."""
    digest = hmac.new(
        TEST_SETTINGS.stripe_webhook_secret.encode(),
        f'{timestamp}.'.encode() + payload,
        hashlib.sha256,
    ).hexdigest()
    return f't={timestamp},v1={digest}'


async def test_create_checkout_returns_the_mocks_payment_page_for_an_open_unpaid_session(
    stripe_payments,
):
    reference = uuid.uuid4()

    checkout = await _create_checkout(stripe_payments, _APPROVED_LINES, reference)
    session = await _fetch_checkout_session(stripe_payments, checkout.provider_ref)

    assert checkout.url == f'{TEST_SETTINGS.stripe_api_url}/pay/{checkout.provider_ref}'
    assert (
        session.status,
        session.payment_status,
        session.amount_total,
        session.currency,
        session.customer_email,
        session.client_reference_id,
    ) == ('open', 'unpaid', 15_000, 'usd', _PA_EMAIL, str(reference))


async def test_create_checkout_with_a_used_idempotency_key_returns_the_first_session(
    stripe_payments,
):
    key = uuid.uuid4()

    first = await _create_checkout(stripe_payments, _APPROVED_LINES, idempotency_key=key)
    second = await _create_checkout(stripe_payments, _APPROVED_LINES, idempotency_key=key)

    assert second == first


async def test_create_checkout_raises_stripe_payments_error_when_stripe_returns_no_url():
    async def _create_session_without_a_url(*_arguments):
        return stripe.checkout.Session.construct_from({'id': 'cs_test_no_url', 'url': None}, 'key')

    # Stripe always gives a hosted session a URL, so only a stand-in client can leave it out.
    client = SimpleNamespace(
        v1=SimpleNamespace(
            checkout=SimpleNamespace(
                sessions=SimpleNamespace(create_async=_create_session_without_a_url)
            )
        )
    )
    payments = StripePayments(client, stripe.HTTPXClient(), TEST_SETTINGS.stripe_webhook_secret)  # type: ignore[arg-type]

    with pytest.raises(StripePaymentsError, match='no URL'):
        await _create_checkout(payments, _APPROVED_LINES)


async def test_get_checkout_session_returns_none_for_an_id_stripe_does_not_know(stripe_payments):
    assert await stripe_payments.get_checkout_session('cs_test_unknown') is None


async def test_a_call_with_a_key_stripe_refuses_raises_a_stripe_payments_error_with_401_not_worth_retrying():
    payments = create_stripe_payments(
        TEST_SETTINGS.model_copy(update={'stripe_secret_key': 'sk_test_wrong'})
    )

    with pytest.raises(StripePaymentsError) as raised:
        await _create_checkout(payments, _APPROVED_LINES)

    await payments.aclose()
    assert (raised.value.status_code, raised.value.retryable) == (401, False)


async def test_a_call_that_cannot_reach_stripe_raises_a_stripe_payments_error_with_no_status_worth_retrying():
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
    assert (raised.value.status_code, raised.value.retryable) == (None, True)


async def test_paying_a_total_ending_in_00_sends_an_event_read_as_paid(
    stripe_payments, stripe_mock
):
    reference = uuid.uuid4()
    checkout = await _create_checkout(stripe_payments, _APPROVED_LINES, reference)

    page = await stripe_mock.post(f'/pay/{checkout.provider_ref}', data={'action': 'pay'})
    outcome = stripe_payments.parse_webhook(
        *await _get_event_sent_about(stripe_mock, checkout.provider_ref)
    )

    assert (page.status_code, page.headers['location']) == (
        303,
        _SUCCESS_URL.replace('{CHECKOUT_SESSION_ID}', checkout.provider_ref),
    )
    assert outcome == PaymentOutcome(reference, checkout.provider_ref, TransactionStatus.PAID)


async def test_paying_a_total_ending_in_99_is_declined_and_sends_no_event(
    stripe_payments, stripe_mock
):
    checkout = await _create_checkout(stripe_payments, _DECLINED_LINES)

    page = await stripe_mock.post(f'/pay/{checkout.provider_ref}', data={'action': 'pay'})
    deliveries = (await stripe_mock.get('/mock/deliveries')).json()['data']
    session = await _fetch_checkout_session(stripe_payments, checkout.provider_ref)

    assert page.status_code == 402 and 'Your card was declined.' in page.text
    assert not any(checkout.provider_ref in d['payload'] for d in deliveries)
    assert (session.status, session.payment_status) == ('open', 'unpaid')


async def test_letting_a_session_expire_sends_an_event_read_as_expired(
    stripe_payments, stripe_mock
):
    reference = uuid.uuid4()
    checkout = await _create_checkout(stripe_payments, _APPROVED_LINES, reference)

    await stripe_mock.post(f'/pay/{checkout.provider_ref}', data={'action': 'expire'})
    outcome = stripe_payments.parse_webhook(
        *await _get_event_sent_about(stripe_mock, checkout.provider_ref)
    )

    assert outcome == PaymentOutcome(reference, checkout.provider_ref, TransactionStatus.EXPIRED)


async def test_expire_checkout_of_an_open_session_returns_true_and_the_session_expires(
    stripe_payments, stripe_mock
):
    checkout = await _create_checkout(stripe_payments, _APPROVED_LINES)

    expired = await stripe_payments.expire_checkout(checkout.provider_ref)
    session = await _fetch_checkout_session(stripe_payments, checkout.provider_ref)
    outcome = stripe_payments.parse_webhook(
        *await _get_event_sent_about(stripe_mock, checkout.provider_ref)
    )

    assert (expired, session.status) == (True, 'expired')
    assert outcome is not None and outcome.status == TransactionStatus.EXPIRED


async def test_expire_checkout_of_a_paid_session_returns_false(stripe_payments, stripe_mock):
    checkout = await _create_checkout(stripe_payments, _APPROVED_LINES)
    await stripe_mock.post(f'/pay/{checkout.provider_ref}', data={'action': 'pay'})

    assert await stripe_payments.expire_checkout(checkout.provider_ref) is False


async def test_expire_checkout_of_an_expired_session_returns_true(stripe_payments):
    checkout = await _create_checkout(stripe_payments, _APPROVED_LINES)
    await stripe_payments.expire_checkout(checkout.provider_ref)

    assert await stripe_payments.expire_checkout(checkout.provider_ref) is True


async def test_expire_checkout_of_a_session_stripe_does_not_know_returns_true(stripe_payments):
    assert await stripe_payments.expire_checkout('cs_test_unknown') is True


async def test_expire_checkout_with_a_key_stripe_refuses_raises_stripe_payments_error():
    payments = create_stripe_payments(
        TEST_SETTINGS.model_copy(update={'stripe_secret_key': 'sk_test_wrong'})
    )

    with pytest.raises(StripePaymentsError):
        await payments.expire_checkout('cs_test_any')

    await payments.aclose()


def test_parse_webhook_rejects_a_body_changed_after_it_was_signed(stripe_payments):
    signature = _sign_payload(b'{"id": "evt_signed"}', int(time.time()))

    with pytest.raises(InvalidWebhookError, match='SignatureVerificationError'):
        stripe_payments.parse_webhook(b'{"id": "evt_changed"}', signature)


def test_parse_webhook_rejects_an_event_signed_more_than_five_minutes_ago(stripe_payments):
    payload = b'{"id": "evt_signed_long_ago"}'

    with pytest.raises(InvalidWebhookError, match='SignatureVerificationError'):
        stripe_payments.parse_webhook(payload, _sign_payload(payload, int(time.time()) - 301))


def test_parse_webhook_rejects_a_signed_body_that_is_not_json(stripe_payments):
    payload = b'not json'

    with pytest.raises(InvalidWebhookError, match='JSONDecodeError'):
        stripe_payments.parse_webhook(payload, _sign_payload(payload, int(time.time())))


def test_parse_webhook_returns_none_for_a_completed_session_that_is_not_yet_paid(stripe_payments):
    session = {
        'id': 'cs_test_unpaid',
        'payment_status': 'unpaid',
        'client_reference_id': str(uuid.uuid4()),
    }

    event = _build_signed_event('checkout.session.completed', session)

    assert stripe_payments.parse_webhook(*event) is None


def test_parse_webhook_returns_none_for_an_event_about_anything_else(stripe_payments):
    session = {'id': 'cs_test_failed', 'client_reference_id': str(uuid.uuid4())}

    event = _build_signed_event('checkout.session.async_payment_failed', session)

    assert stripe_payments.parse_webhook(*event) is None


def test_parse_webhook_returns_none_for_a_session_with_no_reference(stripe_payments):
    session = {'id': 'cs_test_unreferenced', 'client_reference_id': None}

    event = _build_signed_event('checkout.session.expired', session)

    assert stripe_payments.parse_webhook(*event) is None


async def test_each_call_is_logged_with_its_operation_outcome_and_duration_but_not_the_email(
    stripe_payments, caplog
):
    caplog.set_level(logging.INFO, logger='licensing_api.stripe_payments')

    await _create_checkout(stripe_payments, _APPROVED_LINES)
    await stripe_payments.get_checkout_session('cs_test_unknown')

    # The Stripe library's own records are left out: logging_config.py raises its level in the API.
    records = [r for r in caplog.records if r.name == 'licensing_api.stripe_payments']
    calls = [(r.__dict__['operation'], r.__dict__['outcome']) for r in records]
    assert calls == [('create_checkout_session', 'ok'), ('get_checkout_session', 'missing')]
    assert all(isinstance(r.__dict__['duration_ms'], int) for r in records)
    assert not any(_PA_EMAIL in r.getMessage() or _PA_EMAIL in str(r.__dict__) for r in records)


@pytest.mark.parametrize(('status_code', 'retryable'), [(429, True), (500, True), (400, False)])
def test_a_stripe_payments_error_is_worth_retrying_only_for_too_many_requests_or_a_stripe_failure(
    status_code, retryable
):
    assert StripePaymentsError('Stripe failed', status_code=status_code).retryable is retryable
