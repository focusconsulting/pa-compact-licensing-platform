"""Paying for privilege requests: starting a checkout, and recording what the payment provider says became of it.

engineering/docs/stripe.md describes the steps. A request is in at most one checkout that can
still be paid, so a PA cannot pay twice for one request.
"""

from __future__ import annotations

import logging
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any
from uuid import UUID

from sqlalchemy import select as select_columns
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.days import get_compact_today
from licensing_api.errors import AppError, ErrorCode
from licensing_api.payments import CheckoutLine, PaymentOutcome, PaymentProvider
from licensing_api.repo import history
from licensing_api.repo.base import utc_now
from licensing_api.repo.domain_event import EventType, emit_event
from licensing_api.repo.fee import FeeType, get_fee_cents_in_force
from licensing_api.repo.privilege_request import PrivilegeRequest, PrivilegeRequestStatus
from licensing_api.repo.privilege_request_transition import move_privilege_request_to_status
from licensing_api.repo.qualifying_license import QualifyingLicense
from licensing_api.repo.state import State
from licensing_api.repo.transaction import Transaction, TransactionLineItem, TransactionStatus

if TYPE_CHECKING:
    # Annotations only: licensing_api.context imports the repo package, so a runtime import would be circular.
    from licensing_api.context import ChangeContext

logger = logging.getLogger(__name__)

# The client's pages Stripe sends the PA back to. Stripe fills in the session's ID.
PAID_PAGE_PATH = '/privileges/paid?session_id={CHECKOUT_SESSION_ID}'
CHECKOUT_PAGE_PATH = '/privileges/checkout'
# Where a PA who owes nothing goes: their requests show there as submitted.
DASHBOARD_PAGE_PATH = '/dashboard'


@dataclass(frozen=True)
class CheckoutStart:
    """Where to send the PA next, and the transaction, which is None when nothing was owed."""

    transaction: Transaction | None
    url: str


@dataclass(frozen=True)
class PricedFee:
    """One fee for one request: who it is paid to (None for the Commission), and the line the PA sees."""

    request: PrivilegeRequest
    payee_state_code: str | None
    description: str
    amount_cents: int


@dataclass(frozen=True)
class ChargedFee:
    """One fee a transaction charged, as the PA's list of payments and their receipt show it."""

    transaction_id: int
    privilege_request_id: UUID
    remote_state_code: str
    remote_state_name: str
    payee_state_code: str | None
    description: str
    amount_cents: int


def describe_fee(remote_state_name: str, payee_state_code: str | None) -> str:
    """Name a fee for a request to ``remote_state_name``, as Stripe's page, the PA's payments, and the receipt show it."""
    if payee_state_code is None:
        return f'PA Compact Administrative Fee ({remote_state_name})'
    return f'{remote_state_name} Compact Privilege fee'


async def list_charged_fees(
    session: AsyncSession, transactions: Collection[Transaction]
) -> list[ChargedFee]:
    """Return each fee the transactions charged, in the order Stripe's page listed them."""
    rows = await session.execute(
        select_columns(TransactionLineItem, PrivilegeRequest, State)
        .join(
            PrivilegeRequest,
            col(PrivilegeRequest.id) == col(TransactionLineItem.privilege_request_id),
        )
        .join(State, col(State.code) == col(PrivilegeRequest.remote_state_code))
        .where(col(TransactionLineItem.transaction_id).in_([t.id for t in transactions]))
        .order_by(col(TransactionLineItem.id))
    )
    return [
        ChargedFee(
            transaction_id=line.transaction_id,
            privilege_request_id=request.public_id,
            remote_state_code=state.code,
            remote_state_name=state.name,
            payee_state_code=line.state_code,
            description=describe_fee(state.name, line.state_code),
            amount_cents=line.amount_cents,
        )
        for line, request, state in rows.tuples()
    ]


async def start_checkout(
    session: AsyncSession,
    ctx: ChangeContext,
    provider: PaymentProvider,
    *,
    practitioner_id: int,
    request_ids: Sequence[UUID],
    customer_email: str,
    client_base_url: str,
) -> CheckoutStart:
    """Create a checkout for the PA's requests and write its transaction, in the caller's transaction.

    When every fee is $0, the requests are submitted at once, with no checkout. The caller
    commits only after this returns, so nothing is written when the provider fails. Raises
    ``AppError`` when a request is not the PA's or not awaiting payment, was paid for in a
    checkout the provider has not yet reported, or costs less in all than the provider can
    take, and ``PaymentProviderError``.
    """
    requests = await _lock_requests_awaiting_payment(session, practitioner_id, request_ids)
    await expire_open_checkouts(session, ctx, provider, requests)
    fees = await price_fees(session, requests)
    amount_cents = sum(fee.amount_cents for fee in fees)
    if amount_cents == 0:
        for request in requests:
            await _submit_request(session, ctx, request, submitted_at=utc_now())
        return CheckoutStart(None, f'{client_base_url}{DASHBOARD_PAGE_PATH}')
    if amount_cents < provider.minimum_charge_cents:
        raise AppError(
            422,
            ErrorCode.CheckoutTotalTooSmall,
            [
                f'The total of {amount_cents} cents is less than the '
                f'{provider.minimum_charge_cents} cents a card payment can be.'
            ],
        )
    transaction = Transaction(
        practitioner_id=practitioner_id,
        amount_cents=amount_cents,
        provider_ref='',
        created_by=ctx.user_id,
    )
    redirect = await provider.create_checkout(
        reference=transaction.public_id,
        idempotency_key=transaction.idempotency_key,
        lines=[CheckoutLine(fee.description, fee.amount_cents) for fee in fees],
        customer_email=customer_email,
        success_url=f'{client_base_url}{PAID_PAGE_PATH}',
        cancel_url=f'{client_base_url}{CHECKOUT_PAGE_PATH}',
    )
    transaction.provider_ref = redirect.provider_ref
    session.add(transaction)
    await history.write_history(session, ctx, transaction, before=None)
    await emit_event(session, ctx, EventType.PAYMENT_INITIATED, transaction)
    session.add_all(
        TransactionLineItem(
            transaction_id=transaction.id,  # type: ignore[arg-type]  # flushed when its event was recorded
            privilege_request_id=fee.request.id,  # type: ignore[arg-type]  # a loaded request has an id
            state_code=fee.payee_state_code,
            fee_type=FeeType.PRIVILEGE,
            amount_cents=fee.amount_cents,
            created_by=ctx.user_id,
        )
        for fee in fees
    )
    return CheckoutStart(transaction, redirect.url)


async def record_payment_outcome(
    session: AsyncSession, ctx: ChangeContext, outcome: PaymentOutcome
) -> bool:
    """Record that a checkout was paid or expired, in the caller's transaction; False when nothing changed.

    A paid checkout submits each of its requests. An event about a transaction that is unknown or
    already paid or expired changes nothing, so the provider can send an event more than once.
    """
    transaction = (
        await session.scalars(
            select(Transaction)
            .where(col(Transaction.public_id) == outcome.transaction_public_id)
            .with_for_update()
        )
    ).one_or_none()
    if transaction is None or transaction.provider_ref != outcome.provider_ref:
        logger.warning('Payment event for no transaction', extra={'status': outcome.status})
        return False
    if transaction.status != TransactionStatus.INITIATED:
        return False
    if outcome.status == TransactionStatus.EXPIRED:
        await _set_transaction_status(
            session, ctx, transaction, TransactionStatus.EXPIRED, expired_at=utc_now()
        )
        return True
    await _set_transaction_status(
        session, ctx, transaction, TransactionStatus.PAID, paid_at=utc_now()
    )
    await _submit_paid_requests(session, ctx, transaction)
    return True


async def _lock_requests_awaiting_payment(
    session: AsyncSession, practitioner_id: int, request_ids: Sequence[UUID]
) -> list[PrivilegeRequest]:
    """Lock the PA's requests named by ``request_ids``. Raises ``AppError`` unless each is theirs and awaiting payment."""
    requests = list(
        (
            await session.scalars(
                select(PrivilegeRequest)
                .where(
                    col(PrivilegeRequest.public_id).in_(request_ids),
                    col(PrivilegeRequest.practitioner_id) == practitioner_id,
                )
                .order_by(col(PrivilegeRequest.id))
                .with_for_update()
            )
        ).all()
    )
    if len(requests) != len(set(request_ids)):
        raise AppError(404, ErrorCode.NotFound, ['No such privilege request'])
    not_awaiting = [r for r in requests if r.status != PrivilegeRequestStatus.PENDING_PAYMENT]
    if not_awaiting:
        raise AppError(
            409,
            ErrorCode.InvalidTransition,
            [
                f'Privilege request {r.public_id} is {r.status}, not awaiting payment'
                for r in not_awaiting
            ],
        )
    return requests


async def expire_open_checkouts(
    session: AsyncSession,
    ctx: ChangeContext,
    provider: PaymentProvider,
    requests: Sequence[PrivilegeRequest],
) -> None:
    """Expire every checkout that could still be paid for any of ``requests``.

    Raises ``AppError`` when the provider says one was already paid: its event will submit the
    requests.
    """
    open_transactions = (
        await session.scalars(
            select(Transaction)
            .where(
                col(Transaction.status) == TransactionStatus.INITIATED,
                col(Transaction.id).in_(
                    select(col(TransactionLineItem.transaction_id)).where(
                        col(TransactionLineItem.privilege_request_id).in_([r.id for r in requests])
                    )
                ),
            )
            .order_by(col(Transaction.id))
            .with_for_update()
        )
    ).all()
    for transaction in open_transactions:
        if not await provider.expire_checkout(transaction.provider_ref):
            raise AppError(
                409,
                ErrorCode.CheckoutAlreadyPaid,
                ['These requests were paid for in another checkout, which is being recorded'],
            )
        await _set_transaction_status(
            session, ctx, transaction, TransactionStatus.EXPIRED, expired_at=utc_now()
        )


async def expire_open_checkouts_for_practitioner(
    session: AsyncSession, ctx: ChangeContext, provider: PaymentProvider, practitioner_id: int
) -> None:
    """Expire every checkout that could still be paid for the PA's requests awaiting payment.

    Locks those requests first, in ID order, as recording a payment does. Raises ``AppError``
    as ``expire_open_checkouts`` does, and ``PaymentProviderError``.
    """
    awaiting_payment = (
        await session.scalars(
            select(PrivilegeRequest)
            .where(
                col(PrivilegeRequest.practitioner_id) == practitioner_id,
                col(PrivilegeRequest.status) == PrivilegeRequestStatus.PENDING_PAYMENT,
            )
            .order_by(col(PrivilegeRequest.id))
            .with_for_update()
        )
    ).all()
    await expire_open_checkouts(session, ctx, provider, awaiting_payment)


async def price_fees(
    session: AsyncSession, requests: Sequence[PrivilegeRequest]
) -> list[PricedFee]:
    """Return each remote state's and the Commission's fee in force today for each request, leaving out a fee of $0."""
    today = await get_compact_today(session)
    names = {
        state.code: state.name
        for state in (
            await session.scalars(
                select(State).where(col(State.code).in_({r.remote_state_code for r in requests}))
            )
        ).all()
    }
    fees = []
    for request in requests:
        state_name = names[request.remote_state_code]
        for payee in (request.remote_state_code, None):
            amount = await get_fee_cents_in_force(
                session, state_code=payee, fee_type=FeeType.PRIVILEGE, on=today
            )
            if amount:
                fees.append(PricedFee(request, payee, describe_fee(state_name, payee), amount))
    return fees


async def _submit_paid_requests(
    session: AsyncSession, ctx: ChangeContext, transaction: Transaction
) -> None:
    """Move each request the transaction paid for to ``submitted``, recording ``privilege.requested`` for each.

    A request no longer awaiting payment is left as it is and logged: the payment stands, and the
    Commission refunds it by hand.
    """
    paid_for = select(col(TransactionLineItem.privilege_request_id)).where(
        col(TransactionLineItem.transaction_id) == transaction.id
    )
    requests = (
        await session.scalars(
            select(PrivilegeRequest)
            .where(col(PrivilegeRequest.id).in_(paid_for))
            .order_by(col(PrivilegeRequest.id))
            .with_for_update()
        )
    ).all()
    for request in requests:
        if request.status != PrivilegeRequestStatus.PENDING_PAYMENT:
            logger.error(
                'Paid for a privilege request not awaiting payment',
                extra={'privilege_request_id': request.id, 'status': request.status},
            )
            continue
        await _submit_request(session, ctx, request, submitted_at=transaction.paid_at)


async def _submit_request(
    session: AsyncSession,
    ctx: ChangeContext,
    request: PrivilegeRequest,
    *,
    submitted_at: datetime | None,
) -> None:
    """Submit a request, recording its qualifying license's expiry date unless one is already recorded."""
    fields: dict[str, Any] = {'submitted_at': submitted_at}
    if request.ql_expires_on_snapshot is None:
        qualifying_license = await session.get_one(QualifyingLicense, request.qualifying_license_id)
        fields['ql_expires_on_snapshot'] = qualifying_license.expires_on
    await move_privilege_request_to_status(
        session,
        ctx,
        request,
        PrivilegeRequestStatus.SUBMITTED,
        EventType.PRIVILEGE_REQUESTED,
        **fields,
    )


async def _set_transaction_status(
    session: AsyncSession,
    ctx: ChangeContext,
    transaction: Transaction,
    status: TransactionStatus,
    **fields: Any,
) -> None:
    """Write a transaction's new status, its history row, and its event, in the caller's transaction."""
    before = history.snapshot_entity(transaction)
    for name, value in {'status': status, **fields}.items():
        setattr(transaction, name, value)
    transaction.updated_by = ctx.user_id
    await history.write_history(session, ctx, transaction, before=before)
    event = (
        EventType.PAYMENT_PAID if status == TransactionStatus.PAID else EventType.PAYMENT_EXPIRED
    )
    await emit_event(session, ctx, event, transaction)
