"""What the API needs from a card payment provider: a hosted checkout, and the provider's events about it.

The PA pays on a page the provider hosts, so a card never reaches the API. The API writes a
``transactions`` row when it creates the checkout and changes it only when the provider's signed
event says the checkout was paid or expired. Stripe is the provider (engineering/docs/stripe.md).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, Protocol
from uuid import UUID

from licensing_api.repo.transaction import TransactionStatus


class PaymentProviderError(Exception):
    """The provider refused a call or could not be reached.

    ``retryable`` is False when the provider refused the call as sent, so sending it again would
    fail the same way.
    """

    retryable: bool = True


class InvalidWebhookError(Exception):
    """An event's signature does not check, or its body cannot be read."""


@dataclass(frozen=True)
class CheckoutLine:
    """One fee on the checkout page."""

    description: str
    amount_cents: int


@dataclass(frozen=True)
class CheckoutRedirect:
    """Where to send the PA to pay, and the provider's ID for the checkout."""

    url: str
    provider_ref: str


@dataclass(frozen=True)
class PaymentOutcome:
    """What the provider says became of a checkout.

    ``transaction_public_id`` is the reference the API gave when it created the checkout.
    """

    transaction_public_id: UUID
    provider_ref: str
    status: Literal[TransactionStatus.PAID, TransactionStatus.EXPIRED]


class PaymentProvider(Protocol):
    """A card payment provider with a hosted checkout page."""

    minimum_charge_cents: int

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
        """Create a checkout for these fees. Raises ``PaymentProviderError``.

        ``reference`` is the transaction's ``public_id``, which the provider sends back on every
        event about the checkout. A second call with the same ``idempotency_key`` returns the
        first checkout instead of creating another.
        """
        ...

    async def expire_checkout(self, provider_ref: str) -> bool:
        """End a checkout so it can no longer be paid. Raises ``PaymentProviderError``.

        Returns False when the checkout was already paid, so the caller waits for that event.
        """
        ...

    def parse_webhook(self, raw_body: bytes, signature: str) -> PaymentOutcome | None:
        """Check an event's signature over the raw body, then read it. Raises ``InvalidWebhookError``.

        Returns None for an event that changes no transaction, such as a checkout completed by a
        payment method that has not yet settled.
        """
        ...
