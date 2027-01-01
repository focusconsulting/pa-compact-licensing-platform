# Stripe mock

A small Python server in place of Stripe Checkout, for the local stack and
CI. It answers the three calls the API's Stripe client makes (create, read,
and expire a Checkout Session), serves a payment page in place of Stripe's, and posts
the API the events Stripe would, signed as Stripe signs them. The client and
the events are described in
[`engineering/docs/stripe.md`](../../docs/stripe.md).

It is not WireMock, unlike the FSMB and NCCPA mocks, because it has to keep
each session between calls and sign the events it sends.

It needs no setup. It starts with the other local services, on
<http://localhost:8081>, and the `STRIPE_*` values in
[`engineering/api/.env.example`](../../api/.env.example) point the API at it.
If your `.env` lacks those lines, copy them in. From the repository root:

```bash
just up
```

## Paying

The session's `url` opens the payment page,
`http://localhost:8081/pay/<session id>`. It lists each fee and the total:

| Button | Result |
|---|---|
| **Pay**, total ending in `.99` | Declined: the page says so and the session stays open. No event is sent, as with a declined card on Stripe's page |
| **Pay**, any other total | The session is paid. The mock sends `checkout.session.completed`, then sends the browser to the session's `success_url` |
| **Let the session expire** | The session expires and the mock sends `checkout.session.expired`, as Stripe does when a session is not paid in time |
| **Back** | The session's `cancel_url`; the session stays open |

## Events

The mock posts each event to `http://host.docker.internal:8000/api/webhooks/stripe`,
the API running on this machine, signed with `STRIPE_WEBHOOK_SECRET`. It
sends each event once and does not retry. When the API is not running, the
event is still recorded:

```bash
curl -s localhost:8081/mock/deliveries | jq '.data[-1]'
```

Each delivery holds the body, its `Stripe-Signature` header, and the API's
status code or the connection error. To send one again, post its body and
signature to the API.

## How it differs from Stripe

- It accepts one key, `STRIPE_SECRET_KEY` from `.env.example`, and answers
  `401` to any other.
- It keeps sessions in memory: restarting it forgets them.
- It reads only the parameters the API sends: line items with an amount and a
  name, the success and cancel URLs, the PA's email, and the reference. It
  ignores the rest, where Stripe would refuse what it does not recognise.
- Expiring a session that is not open answers `400`, as Stripe does, but
  with no error code.
- An idempotency key used again returns the first session, even if the
  parameters differ; Stripe would refuse the call.
- `GET /mock/deliveries` is the mock's own; Stripe has no such call.
