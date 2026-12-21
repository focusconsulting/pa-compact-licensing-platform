# Stripe

PAs pay their privilege fees by card through Stripe. Card details go only
to Stripe; the system never receives them. Stripe tells the API that a
payment completed, failed, or expired by sending events to
`/api/webhooks/stripe`.

## Accounts

| Environment | Stripe account | Mode |
|---|---|---|
| Local | none: the local stack runs without Stripe | |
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
