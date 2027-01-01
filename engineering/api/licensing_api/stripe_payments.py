"""Stripe, which takes PAs' card payments: Checkout Sessions, and the events Stripe sends about them.

The API never sees a card. It creates a Checkout Session, a payment page that Stripe hosts, and
sends the PA there. Stripe then sends the API an event when the payment completes or the session
expires. ``STRIPE_API_URL`` says where Stripe is: the mock in engineering/mocks/stripe locally,
Stripe itself in AWS (engineering/docs/stripe.md).
"""

import logging
import time
from collections.abc import Awaitable, Sequence
from typing import Literal
from uuid import UUID

import stripe
from stripe.checkout import Session
from stripe.params.checkout import SessionCreateParams

from licensing_api.config import Settings
from licensing_api.payments import (
    CheckoutLine,
    CheckoutRedirect,
    InvalidWebhookError,
    PaymentOutcome,
    PaymentProviderError,
)
from licensing_api.repo.transaction import TransactionStatus

logger = logging.getLogger(__name__)

CURRENCY = 'usd'


class StripePaymentsError(PaymentProviderError):
    """Stripe failed or refused the call."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        # A 4xx other than 429 (too many requests) means Stripe refused what was sent.
        self.retryable = status_code is None or status_code == 429 or status_code >= 500


class StripePayments:
    """The payment provider, Stripe. It holds the HTTP connection pool, so a process shares one instance."""

    # Stripe's smallest charge in US dollars.
    minimum_charge_cents = 50

    def __init__(
        self, client: stripe.StripeClient, http_client: stripe.HTTPXClient, webhook_secret: str
    ) -> None:
        self._client = client
        self._http_client = http_client
        self._webhook_secret = webhook_secret

    async def create_checkout(
        self,
        *,
        reference: UUID,
        idempotency_key: UUID,
        lines: Sequence[CheckoutLine],
        customer_email: str,
        success_url: str,
        cancel_url: str,
    ) -> CheckoutRedirect:
        """Create a Checkout Session for these fees; the PA pays on the page at its URL.

        ``reference`` comes back as ``client_reference_id`` on every event about the session. A
        second call with the same ``idempotency_key`` returns the first call's session.
        """
        params: SessionCreateParams = {
            'mode': 'payment',
            'line_items': [
                {
                    'quantity': 1,
                    'price_data': {
                        'currency': CURRENCY,
                        'unit_amount': line.amount_cents,
                        'product_data': {'name': line.description},
                    },
                }
                for line in lines
            ],
            'client_reference_id': str(reference),
            'customer_email': customer_email,
            'success_url': success_url,
            'cancel_url': cancel_url,
        }
        session = await self._call_stripe(
            'create_checkout_session',
            self._client.v1.checkout.sessions.create_async(
                params, {'idempotency_key': str(idempotency_key)}
            ),
        )
        if session.url is None:
            raise StripePaymentsError('Stripe created a Checkout Session with no URL.')
        return CheckoutRedirect(url=session.url, provider_ref=session.id)

    async def expire_checkout(self, provider_ref: str) -> bool:
        """Expire a Checkout Session so it can no longer be paid; False when it was already paid.

        Stripe refuses to expire a session that is not open, so the session is then fetched to
        see whether it was paid. A session Stripe does not know can never be paid, so it counts
        as expired.
        """
        try:
            await self._call_stripe(
                'expire_checkout_session',
                self._client.v1.checkout.sessions.expire_async(provider_ref),
            )
            return True
        except StripePaymentsError as error:
            if error.status_code == 404:
                return True
            if error.status_code != 400:
                raise
        session = await self.get_checkout_session(provider_ref)
        return session is None or session.status != 'complete'

    async def get_checkout_session(self, session_id: str) -> Session | None:
        """Fetch a Checkout Session; ``None`` when Stripe has none with this ID."""
        try:
            return await self._call_stripe(
                'get_checkout_session', self._client.v1.checkout.sessions.retrieve_async(session_id)
            )
        except StripePaymentsError as error:
            if error.status_code == 404:
                return None
            raise

    def parse_webhook(self, raw_body: bytes, signature: str) -> PaymentOutcome | None:
        """Read an event Stripe sent, after checking its ``Stripe-Signature`` header over the raw body.

        An event signed more than five minutes ago is refused, so a captured event can't be
        replayed. A completed session that is paid is ``paid``, and an expired one ``expired``.
        Any other event, such as a session completed by a payment that has not yet settled,
        returns None.
        """
        try:
            event = self._client.construct_event(raw_body, signature, self._webhook_secret)
        except (stripe.SignatureVerificationError, ValueError) as error:
            logger.warning('Stripe event rejected', extra={'error': type(error).__name__})
            raise InvalidWebhookError(f'Stripe event rejected: {type(error).__name__}.') from None
        session = event.data.object.to_dict()
        if event.type == 'checkout.session.completed' and session.get('payment_status') == 'paid':
            status: Literal[TransactionStatus.PAID, TransactionStatus.EXPIRED] = (
                TransactionStatus.PAID
            )
        elif event.type == 'checkout.session.expired':
            status = TransactionStatus.EXPIRED
        else:
            logger.info('Stripe event ignored', extra={'event_type': event.type})
            return None
        try:
            reference = UUID(session.get('client_reference_id') or '')
        except ValueError:
            logger.warning('Stripe event has no reference', extra={'event_type': event.type})
            return None
        return PaymentOutcome(
            transaction_public_id=reference, provider_ref=session['id'], status=status
        )

    async def aclose(self) -> None:
        """Close the connection pool."""
        await self._http_client.close_async()

    async def _call_stripe[T](self, operation: str, request: Awaitable[T]) -> T:
        """Await one call to Stripe and log its outcome and duration under the name ``operation``.

        Raises ``StripePaymentsError``, with Stripe's status code, when Stripe refuses or fails.
        """
        started = time.monotonic()
        try:
            result = await request
        except stripe.StripeError as error:
            log = {
                'operation': operation,
                'status_code': error.http_status,
                'outcome': 'missing' if error.http_status == 404 else 'failed',
                'error': type(error).__name__,
                'duration_ms': round((time.monotonic() - started) * 1000),
            }
            logger.warning('Stripe call', extra=log)
            # Stripe's message can repeat what was sent, such as the PA's email, so it is left out
            # along with the cause that carries it.
            raise StripePaymentsError(
                f'Stripe {operation} call failed: {type(error).__name__} ({error.code}).',
                status_code=error.http_status,
            ) from None
        logger.info(
            'Stripe call',
            extra={
                'operation': operation,
                'status_code': 200,
                'outcome': 'ok',
                'duration_ms': round((time.monotonic() - started) * 1000),
            },
        )
        return result


def create_stripe_payments(settings: Settings) -> StripePayments:
    """Build the Stripe client for these settings.

    The library retries a call that fails to connect, or that Stripe answers with a conflict or
    an error of its own, twice. A create call carries the caller's idempotency key, so a retry
    never creates a second session.
    """
    http_client = stripe.HTTPXClient(timeout=10)
    client = stripe.StripeClient(
        settings.stripe_secret_key,
        base_addresses={'api': settings.stripe_api_url},
        http_client=http_client,
        max_network_retries=2,
    )
    return StripePayments(client, http_client, settings.stripe_webhook_secret)
