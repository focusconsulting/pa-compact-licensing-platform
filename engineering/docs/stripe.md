# Stripe

PAs pay their privilege fees by card through Stripe. Card details go only
to Stripe; the system never receives them. Stripe tells the API that a
payment completed, failed, or expired by sending events to
`/api/webhooks/stripe`.

## Accounts

| Environment | Stripe account | Mode |
|---|---|---|
| Local | the [Stripe mock](../mocks/stripe/README.md); or an engineer's own sandbox with `just up-stripe` | sandbox only |
| Staging | an account that is never activated, sandbox `staging` | sandbox only |
| Prod | the Commission's own account | sandbox for testing, live for real payments |

An account that is never activated has no business details or bank
account, so it cannot take real money. A sandbox is a separate copy of an
account, with its own keys, endpoints, and payments.

Stripe can't copy settings from one account to another, so
`just stripe-setup` sets up any account the same way.

## Getting access

The account's owner invites each engineer from **Settings > Team and
security**, with the **Developer** role, to the sandboxes only. A
sandbox-only member can't see or change live mode. Every member turns on
two-step authentication.

## Keys

| Key | Permissions | Used by | Kept in |
|---|---|---|---|
| The API's key | Checkout Sessions write; Events and Webhook Endpoints read | the API | `secret_key` in `<environment>-stripe-credentials` |
| A setup key | Webhook Endpoints write | `just stripe-setup` | nowhere: given when the script runs |

Both are restricted keys, created in **Developers > API keys > Create
restricted key**, in the sandbox or mode they are for. A sandbox key starts
`rk_test_`, a live key `rk_live_`. The script takes only a live key for
`prod`, and only a sandbox key for any other environment.

## Running locally

`just up` starts the Stripe mock and points the API at it. The
[mock's README](../mocks/stripe/README.md) says which totals it declines and
how to see the events it sent.

To pay on Stripe's own page with its test cards instead, use a sandbox key.
`read -s` takes the key without showing it or keeping it in the shell's
history:

```bash
read -rs STRIPE_SECRET_KEY && export STRIPE_SECRET_KEY
just up-stripe
```

`just up-stripe` runs the Stripe CLI in Docker, which forwards the
sandbox's events to the API on this machine, and gives the API the secret
the CLI signs them with. Card `4242 4242 4242 4242` is approved and
`4000 0000 0000 0002` is declined, with any future date and any CVC.

## Using the client

The API creates one client at start-up, and routes take it with
`Depends(get_payment_provider)`. It implements `PaymentProvider`
(`licensing_api/payments.py`):

```python
from licensing_api.config import settings
from licensing_api.payments import CheckoutLine
from licensing_api.stripe_payments import create_stripe_payments

payments = create_stripe_payments(settings)  # one per process: it holds the connection pool
checkout = await payments.create_checkout(
    reference=transaction.public_id,
    idempotency_key=transaction.idempotency_key,
    lines=[CheckoutLine('Colorado Compact Privilege fee', 10_000), CheckoutLine('PA Compact Administrative Fee (Colorado)', 5_000)],
    customer_email=pa_email,
    success_url='https://<site>/privileges/paid?session_id={CHECKOUT_SESSION_ID}',
    cancel_url='https://<site>/privileges/checkout',
)
# Send the PA to checkout.url. checkout.provider_ref is the session's ID.

outcome = payments.parse_webhook(raw_body, request.headers['Stripe-Signature'])
await payments.aclose()
```

| Outcome | What the client does |
|---|---|
| A session created | `create_checkout` returns its URL and ID |
| A session expired, already expired, or unknown to Stripe | `expire_checkout` returns `True` |
| A session already paid | `expire_checkout` returns `False` |
| Stripe refuses the key or the call, or can't be reached after two retries | Raises `StripePaymentsError`, a `PaymentProviderError`, with Stripe's status code when it answered |
| A completed and paid session, or an expired one | `parse_webhook` returns the transaction's reference and `paid` or `expired` |
| Any other event, or a session with no reference | `parse_webhook` returns `None` |
| An event whose signature doesn't check, signed more than five minutes ago, or not JSON | Raises `InvalidWebhookError` |

Each call is logged as `Stripe call` with `operation`, `status_code`,
`outcome` (`ok`, `missing`, or `failed`), and `duration_ms`. The PA's email,
the fees, and Stripe's error message are never logged.

## Paying for privilege requests

Routes reach the provider through `PaymentProvider` in
`licensing_api/payments.py`, not through Stripe's client, and record each
payment in `transactions` and `transaction_line_items`
([data model](data-model.md#transactions)).

`POST /api/me/privilege-requests` creates the requests, one per state, each
`pending_payment`. `GET /api/me/privilege-requests/awaiting-payment` lists
them with the fees a checkout would charge today, priced the same way as
step 3 below, so the page before Stripe's shows the total the PA will pay.

Starting a checkout:

1. Lock the PA's `pending_payment` requests being paid for.
2. If any of them is in an `initiated` transaction, expire that checkout
   with `expire_checkout` and mark the transaction `expired`, recording
   `payment.expired`. If the
   provider says it was already paid, answer 409: its event will submit the
   requests.
3. Price a line for each request's remote state fee and the Commission's
   fee in force today, leaving out a fee of $0, and make the transaction's
   `public_id` and `idempotency_key` in code. If every fee is $0, submit
   the requests, with no transaction, and answer with the dashboard's URL.
   If the total is under the 50 cents Stripe can charge, answer 422.
4. Call `create_checkout` with the `public_id` as the reference and the
   `idempotency_key`. Then write the transaction, with the `provider_ref`
   the provider returned, and its lines, record `payment.initiated`,
   commit, and answer with the URL.

If the provider fails, nothing is committed. When it could not be reached,
or failed on its side, the PA is asked to try again. When it refused the
call as sent, trying again would fail the same way, so the API answers 500
and logs it. This is the one route that calls another service before it answers,
because the PA cannot pay until they have the checkout's URL. The call has
a 10-second timeout.

The provider's event, read with `parse_webhook`:

| Outcome | What the API does |
|---|---|
| `paid` | Marks the transaction `paid` with `payment.paid`, which sends the PA one receipt listing each fee. Moves each of its requests to `submitted`, and records `privilege.requested` for each, which tells the remote state |
| `expired` | Marks the transaction `expired` with `payment.expired`, which no handler reads. The requests stay `pending_payment`, and nothing is sent |
| None, an unknown reference, or a transaction already `paid` or `expired` | Changes nothing and answers 200, so the provider stops sending it |
| A signature that doesn't check | Answers 400 |

A declined card sends no event: the PA sees the decline on the provider's
page and can try another card until the checkout expires.

`GET /api/me/transactions` lists the PA's paid checkouts with each fee they
charged, named as on the provider's page. A checkout that was never paid is
left out.

## Setting up an environment

`just stripe-setup` makes sure the account has one webhook endpoint for the
environment's site, sending only the events the API handles, in the Stripe
API version the API reads. When it creates the endpoint, it puts the
endpoint's signing secret in `<environment>-stripe-credentials` in Secrets
Manager. The secret is never written to disk or printed.

1. Apply the environment's `app` component, which creates the empty
   `<environment>-stripe-credentials` secret:

   ```bash
   cd engineering/infrastructure
   just apply app staging
   ```

2. Sign in to the environment's AWS account, then run the script with a
   setup key. It asks for the key when `STRIPE_API_KEY` is not set:

   ```bash
   cd engineering/api
   just stripe-setup staging
   ```

3. Do what the script prints at the end in the Stripe Dashboard: Stripe's
   API can't set two-step authentication, team members, restricted keys,
   or the business name and branding customers see.
4. Put the API's key in the secret, keeping the `webhook_secret` the script
   stored. `read -s` takes the key without showing it or keeping it in the
   shell's history:

   ```bash
   read -rs STRIPE_API_SECRET_KEY
   aws secretsmanager get-secret-value --secret-id staging-stripe-credentials \
       --query SecretString --output text \
     | jq -c --arg key "$STRIPE_API_SECRET_KEY" '.secret_key = $key' \
     | aws secretsmanager put-secret-value --secret-id staging-stripe-credentials \
       --secret-string file:///dev/stdin
   ```

The script reads the site's address from `dns_name` in the environment's
`app.tfvars`. Run it again whenever you like: a second run changes nothing.
When the endpoint has drifted, it puts the events back and turns the
endpoint on. It exits with 1 and leaves the endpoint alone in the cases
only a person can fix:

| The script prints | Do this |
|---|---|
| `N endpoints send to ...` | Delete all but one in **Developers > Webhooks**, then run it again |
| `... sends events in API version ...` | Delete the endpoint, then run it again: Stripe can't change an endpoint's version |
| `... has no webhook_secret ...` | Delete the endpoint, then run it again: Stripe shows a signing secret only when it creates the endpoint |

## Moving to another account

To set up the Commission's account, or a new sandbox, the account's owner
invites an engineer as Developer and creates a setup key there. The
engineer then follows [Setting up an environment](#setting-up-an-environment)
for the environment that account serves. Nothing moves between accounts:
the script builds the same setup in the new one, with a new signing secret.
