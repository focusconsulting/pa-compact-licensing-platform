"""Stripe, which takes PAs' card payments: Checkout Sessions, and the events Stripe sends about them.

The API never sees a card. It creates a Checkout Session, a payment page that Stripe hosts, and
sends the PA there. Stripe then sends the API an event when the payment completes or the session
expires. ``STRIPE_API_URL`` says where Stripe is: the mock in engineering/mocks/stripe locally,
Stripe itself in AWS (engineering/docs/stripe.md).
"""

import logging
import time
from collections.abc import Awaitable, Sequence
from dataclasses import dataclass

import stripe
from stripe.checkout import Session
from stripe.params.checkout import SessionCreateParams

from licensing_api.config import Settings

logger = logging.getLogger(__name__)

CURRENCY = 'usd'


class StripePaymentsError(Exception):
    """Stripe failed or refused the call, or sent an event whose signature does not check."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class CheckoutLine:
    """One fee on the Checkout page: what it is for, and its amount in cents."""

    description: str
    amount_cents: int


class StripePayments:
    """Calls Stripe. It holds the HTTP connection pool, so a process shares one instance."""

    def __init__(
        self, client: stripe.StripeClient, http_client: stripe.HTTPXClient, webhook_secret: str
    ) -> None:
        self._client = client
        self._http_client = http_client
        self._webhook_secret = webhook_secret

    async def create_checkout_session(
        self,
        *,
        lines: Sequence[CheckoutLine],
        reference: str,
        customer_email: str,
        success_url: str,
        cancel_url: str,
        idempotency_key: str,
    ) -> Session:
        """Create a Checkout Session for these fees; the PA pays on the page at its ``url``.

        ``reference`` comes back as ``client_reference_id`` on the session and on every event
        about it. A second call with the same ``idempotency_key`` returns the first call's session
        instead of creating another. Raises ``StripePaymentsError`` when Stripe refuses or fails.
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
            'client_reference_id': reference,
            'customer_email': customer_email,
            'success_url': success_url,
            'cancel_url': cancel_url,
        }
        return await self._call(
            'create_checkout_session',
            self._client.v1.checkout.sessions.create_async(
                params, {'idempotency_key': idempotency_key}
            ),
        )

    async def get_checkout_session(self, session_id: str) -> Session | None:
        """Fetch a Checkout Session; ``None`` when Stripe has none with this ID."""
        try:
            return await self._call(
                'get_checkout_session', self._client.v1.checkout.sessions.retrieve_async(session_id)
            )
        except StripePaymentsError as error:
            if error.status_code == 404:
                return None
            raise

    def read_event(self, payload: bytes, signature_header: str | None) -> stripe.Event:
        """Read an event Stripe sent, after checking its ``Stripe-Signature`` header.

        The signature covers the body exactly as received, so ``payload`` is the raw body. An
        event signed more than five minutes ago is refused, so a captured event can't be replayed.
        Raises ``StripePaymentsError`` when the signature does not check or the body is not JSON.
        """
        try:
            return self._client.construct_event(payload, signature_header, self._webhook_secret)
        except (stripe.SignatureVerificationError, ValueError) as error:
            logger.warning('Stripe event rejected', extra={'error': type(error).__name__})
            raise StripePaymentsError(f'Stripe event rejected: {type(error).__name__}.') from None

    async def aclose(self) -> None:
        """Close the connection pool."""
        await self._http_client.close_async()

    async def _call[T](self, operation: str, request: Awaitable[T]) -> T:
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
