---
category: architecture
status: proposed
date: 2026-12-16
---

# ADR-0031: Card Payments Through Stripe Checkout

## Status

Proposed

## Date

2026-12-16

## Context

A PA pays for one or more privilege requests in one payment: each remote state's privilege fee, plus the Commission's fee per privilege when it is above $0 ([FLOW-03](../../product/context/flows/03-payment-and-remote-state-issuance.md)). A request moves from `pending_payment` to `submitted` only when the payment is approved, and the remote state issues only on a paid request. The Commission bears the processor's costs, and Focus is not responsible for reconciliation or settlement (SOW §7.4).

The processor is Stripe. FLOW-03 was drawn for Authorize.net's Accept UI lightbox, which no longer applies. The constitution requires:

- **Principle IV:** a local stand-in that the API reaches through its production client, with no credentials on a laptop or in CI.
- **Principle VI:** a request writes its rows, history, and events in one database transaction and calls no other service.
- **Principle VII:** card data never reaches our systems, and a webhook checks its signature over the raw body before acting on it.

Stripe offers three ways to take a card. **Checkout** is a payment page Stripe hosts, which the PA's browser is sent to. The **Payment Element** is a card form Stripe renders inside our page. A form of our own, sending only a token, is the third. Prices are either inline on each call (`price_data`) or Products and Prices kept in Stripe's catalogue. Stripe reports what happened to a checkout by signed events (`checkout.session.completed`, `.expired`, `.async_payment_failed`) and sends no event when a card is declined: the PA sees the decline on Stripe's page and tries again.

## Decision

1. **Hosted Checkout, card only.** The API creates a Checkout Session in `payment` mode and sends the PA to its URL. Stripe returns the PA to the client's success or cancel page. The client needs no publishable key, and the Content Security Policy is unchanged, because the card form is on Stripe's domain.
2. **Inline `price_data`, one line per fee.** Each line is a remote state's privilege fee or the Commission's fee for one request, priced from `fees` on the day of checkout. A fee of $0 has no line. The system's fee schedule stays the only one, and nothing is kept in step with Stripe's catalogue.
3. **`PaymentProvider` is the seam.** Routes call `create_checkout`, `expire_checkout`, and `parse_webhook` in `licensing_api/payments.py`, never Stripe's client. A move to the Payment Element changes the client and the adapter, not the routes or the tables.
4. **Transactions record what Stripe said.** `transactions` is `initiated`, then `paid` or `expired`, and `transaction_line_items` keeps each fee as charged. The transaction's `public_id` is the session's `client_reference_id`, and its `idempotency_key` is the key on the create call, so a retried call cannot create a second session. There is no `declined` status, and the unused `payment.declined` event is retired: no event reports a decline, and an expired checkout leaves the requests `pending_payment`, with no email.
5. **A request is in at most one open checkout.** Starting a checkout, or withdrawing a request, first expires the request's `initiated` session at Stripe. When Stripe says that session was already paid, the API answers 409 and its event submits the request. A PA therefore cannot pay twice for one request, and the 60-day job never withdraws a request while it is in an `initiated` transaction.
6. **The webhook acts in the request.** `POST /api/webhooks/stripe` checks `Stripe-Signature` over the raw body, then, in one database transaction, marks the transaction `paid` and its requests `submitted` with one `privilege.requested` event each, or marks it `expired`. Each change to a transaction records `payment.initiated`, `.paid`, or `.expired`. `payment.paid` sends the PA one receipt for the whole payment, listing each fee, and no handler reads the other two. An event for an unknown or already final transaction changes nothing and answers 200. This is an ordinary write under Principle VI: the receipt and the remote state's notice go out from the Worker.
7. **Creating the session is the one exception to Principle VI.** The PA cannot pay until the API answers with the session's URL, so the checkout route calls Stripe before it answers. The transaction and its lines are written in the same database transaction as the call, and nothing is committed when Stripe fails. The call has a 10-second timeout, and the Stripe library retries a failed connection twice.
8. **A Python mock, not WireMock, stands in for Stripe locally.** `engineering/mocks/stripe` keeps the sessions it creates, serves a payment page, and posts signed events to the API when a session is paid or expired. A total ending in `.99` is declined with no event, as Stripe does. `just up-stripe` uses a real sandbox instead, through the Stripe CLI.

## Pros and cons

### Hosted Checkout (chosen)

- Pro: the smallest PCI scope (SAQ A), since the card form is Stripe's page.
- Pro: Stripe maintains the form's validation, 3-D Secure, and the decline-and-retry loop.
- Pro: no publishable key or CSP change in the client.
- Con: the PA leaves the site to pay, and the page's accessibility is Stripe's, not ours to fix.
- Con: one call to Stripe inside a request.

### Payment Element inside our page

- Pro: the PA never leaves the site.
- Con: a publishable key, Stripe's script, and frames in the CSP, and the client must handle 3-D Secure and the confirmation step.
- Con: still a call to Stripe inside a request, to create the payment.

### Our own form sending a token

- Pro: full control of the form's accessibility.
- Con: SAQ A-EP, since our page handles the card form, and all of the Payment Element's costs.

### Products and Prices in Stripe's catalogue

- Pro: Stripe's reports group payments by product.
- Con: a second fee schedule that must be changed whenever a state changes its fee, on the day it takes effect. The line items already group payments by state.

### Creating the session in the Worker

- Pro: no exception to Principle VI.
- Con: the browser polls until the Worker has created the session, which adds a status endpoint and a waiting page, and a slower payment, to avoid one call with a short timeout.

### WireMock as the local Stripe

- Pro: the stand-in the FSMB and NCCPA clients use.
- Con: it keeps no state between calls, so a session created by one call cannot be read, paid, or expired by the next.
- Con: it cannot compute the HMAC signature that every Stripe event carries without a Java extension.

### Stripe's `stripe-mock`

- Pro: Stripe's own, generated from its OpenAPI document.
- Con: stateless, with no payment page and no events, so the webhook could not be exercised.

## Consequences

- The constitution's technology list names Stripe Checkout as the processor.
- `privilege_requests` moves only along `PRIVILEGE_REQUEST_TRANSITIONS`, and `tests/flows/test_flows_match_the_code.py` keeps FLOW-06 equal to it.
- A declined card leaves no record in the system. Stripe's dashboard has it.
- A Stripe outage stops new checkouts. The PA sees an error and tries again, and nothing is left half-written.
- An expired checkout sends nothing to the PA. Their requests stay `pending_payment` until they pay, cancel, or the 60-day job withdraws them.
- Refunds are not built, since fees are non-refundable (Rule 3 §3.4(c)(4)). A double payment cannot happen through the API; Stripe's dashboard refunds any payment by hand.
- Settlement status is not recorded. The transactions show what Stripe approved, not what was deposited.
