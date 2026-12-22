"""Routes for paying privilege fees: a PA starts a checkout, and Stripe reports what became of it.

The PA pays on Stripe's page, so no card details reach these routes. engineering/docs/stripe.md
describes the steps.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from licensing_api.checkout import record_payment_outcome, start_checkout
from licensing_api.config import Settings, get_settings
from licensing_api.context import (
    ChangeContext,
    get_change_context,
    get_request_id,
    get_system_context,
)
from licensing_api.dependencies import get_db_session, get_payment_provider
from licensing_api.errors import AppError, ErrorCode
from licensing_api.payments import InvalidWebhookError, PaymentProvider, PaymentProviderError
from licensing_api.permissions import Permission, public, require
from licensing_api.practitioners import get_own_practitioner_id
from licensing_api.repo.user import User
from licensing_api.responses import Data, example

me = APIRouter(prefix='/payments')
webhooks = APIRouter(dependencies=[public()])

# More than the number of states, so one checkout can cover a request to every live state.
_MAX_REQUESTS_PER_CHECKOUT = 60


class CheckoutCreate(BaseModel):
    """The PA's privilege requests to pay for in one checkout."""

    model_config = ConfigDict(
        extra='forbid',
        json_schema_extra=example(privilege_request_ids=['0f9e8d7c-6b5a-4c3d-2e1f-0a9b8c7d6e5f']),
    )

    privilege_request_ids: list[UUID] = Field(min_length=1, max_length=_MAX_REQUESTS_PER_CHECKOUT)


class CheckoutOut(BaseModel):
    """A checkout the PA pays on Stripe's page, or, when nothing is owed, where to go instead."""

    model_config = ConfigDict(
        json_schema_extra=example(
            transaction_id='3c2b1a09-8f7e-4d6c-5b4a-39281706f5e4',
            amount_cents=22_500,
            checkout_url='https://checkout.stripe.com/c/pay/cs_test_a1b2c3',
        )
    )

    transaction_id: UUID | None = Field(
        description='Null when every fee was $0 and the requests were submitted without a payment.'
    )
    amount_cents: int
    checkout_url: str = Field(
        description="Stripe's payment page, or the dashboard when nothing was owed."
    )


class StripeEventReceipt(BaseModel):
    """Whether a Stripe event changed a transaction. Stripe reads only the status code."""

    model_config = ConfigDict(json_schema_extra=example(recorded=True))

    recorded: bool


@me.post(
    '/checkout',
    status_code=201,
    name='Pay for my privilege requests',
    description=(
        "Creates a checkout on Stripe's page for each request's remote state fee and the "
        "Commission's fee in force today, and answers with the page to send the PA to. "
        'An earlier checkout for any of the requests that is still open is ended first. A request '
        "that is not the caller's is `404 NOT_FOUND`; one not awaiting payment is `409 "
        'INVALID_TRANSITION`; one already paid for in a checkout Stripe has not yet reported is '
        '`409 CHECKOUT_ALREADY_PAID`. When every fee is $0 the requests are submitted at once and '
        'the answer sends the PA to the dashboard; a total under the 50 cents Stripe can take is '
        '`422 CHECKOUT_TOTAL_TOO_SMALL`. When Stripe cannot be reached nothing is saved: `503 '
        "PAYMENT_PROVIDER_UNAVAILABLE`. When Stripe refuses the call it is the API's fault, and "
        'nothing is saved: `500`.'
    ),
)
async def pay_for_my_privilege_requests(
    body: CheckoutCreate,
    caller: Annotated[User, require(Permission.MANAGE_OWN_RECORD)],
    ctx: Annotated[ChangeContext, Depends(get_change_context)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    provider: Annotated[PaymentProvider, Depends(get_payment_provider)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> Data[CheckoutOut]:
    """Start a checkout for the caller's requests. Stripe is called before the answer, because the PA needs the page to pay on."""
    practitioner_id = await get_own_practitioner_id(session, caller)
    try:
        started = await start_checkout(
            session,
            ctx,
            provider,
            practitioner_id=practitioner_id,
            request_ids=body.privilege_request_ids,
            customer_email=caller.email,
            client_base_url=settings.client_base_url,
        )
    except PaymentProviderError as error:
        # Nothing was committed: the session's work is discarded when the request ends. A call
        # Stripe refused would fail again, so it is the API's error, not one to try again later.
        if not error.retryable:
            raise
        raise AppError(
            503,
            ErrorCode.PaymentProviderUnavailable,
            ['The payment page could not be opened. Try again in a few minutes.'],
        ) from error
    await session.commit()
    transaction = started.transaction
    return Data(
        data=CheckoutOut(
            transaction_id=transaction.public_id if transaction else None,
            amount_cents=transaction.amount_cents if transaction else 0,
            checkout_url=started.url,
        )
    )


@webhooks.post(
    '/stripe',
    name='Receive a Stripe event',
    description=(
        'Stripe calls this when a checkout is paid or expires. The `Stripe-Signature` header is '
        'checked over the body exactly as sent, so the route needs no sign-in. An event with a '
        'signature that does not check, or signed more than five minutes ago, is `400 '
        'INVALID_SIGNATURE` and changes nothing. An event sent again changes nothing.'
    ),
)
async def receive_stripe_event(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    provider: Annotated[PaymentProvider, Depends(get_payment_provider)],
) -> Data[StripeEventReceipt]:
    """Record a paid or expired checkout that Stripe reports."""
    raw_body = await request.body()
    try:
        outcome = provider.parse_webhook(raw_body, request.headers.get('Stripe-Signature', ''))
    except InvalidWebhookError as error:
        raise AppError(400, ErrorCode.InvalidSignature, [str(error)]) from error
    recorded = False
    if outcome is not None:
        recorded = await record_payment_outcome(
            session, await get_system_context(session, get_request_id(request)), outcome
        )
        await session.commit()
    return Data(data=StripeEventReceipt(recorded=recorded))
