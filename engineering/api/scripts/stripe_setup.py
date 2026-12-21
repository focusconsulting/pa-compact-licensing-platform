"""Set up a Stripe account the way the API needs it: one webhook endpoint, and its signing secret in Secrets Manager.

Run with ``just stripe-setup <environment>``. It can be run again at any time: a second run
changes nothing. engineering/docs/stripe.md says which key to give it and what to set up by hand.
"""

import getpass
import json
import os
import sys
from typing import Any, Literal

import boto3
import stripe

WEBHOOK_PATH = '/api/webhooks/stripe'
type WebhookEvent = Literal[
    'checkout.session.async_payment_failed',
    'checkout.session.completed',
    'checkout.session.expired',
]
# Every other event is left off, so Stripe never sends the API one it doesn't handle.
WEBHOOK_EVENTS: list[WebhookEvent] = [
    'checkout.session.async_payment_failed',
    'checkout.session.completed',
    'checkout.session.expired',
]
LIVE_KEY_PREFIXES = ('sk_live_', 'rk_live_')
MANUAL_CHECKLIST = """\
Set these in the Stripe Dashboard; Stripe's API can't:
  - Two-step authentication for every team member (Settings > Personal details).
  - Team members invited as Developer, to sandboxes only (Settings > Team and security).
  - A restricted key for the API: Checkout Sessions write; Events and Webhook Endpoints read;
    everything else none. Put it in {credentials_id} as secret_key.
  - The business name, statement descriptor, and branding customers see (Settings > Business)."""


def set_up_stripe_account(
    stripe_client: stripe.StripeClient,
    secrets_client: Any,
    environment: str,
    site_url: str,
) -> int:
    """Create or correct the environment's webhook endpoint, and return the exit code: 1 when something needs a person."""
    credentials_id = f'{environment}-stripe-credentials'
    webhook_url = site_url.rstrip('/') + WEBHOOK_PATH
    credentials = json.loads(
        secrets_client.get_secret_value(SecretId=credentials_id)['SecretString']
    )
    endpoints = [
        endpoint
        for endpoint in stripe_client.v1.webhook_endpoints.list().auto_paging_iter()
        if endpoint.url == webhook_url
    ]
    if len(endpoints) > 1:
        print(
            f'{len(endpoints)} endpoints send to {webhook_url}; delete all but one in the Dashboard.'
        )
        return 1
    if not endpoints:
        _create_webhook_endpoint(
            stripe_client, secrets_client, credentials_id, credentials, environment, webhook_url
        )
        exit_code = 0
    else:
        exit_code = _correct_webhook_endpoint(
            stripe_client, endpoints[0], credentials, credentials_id
        )
    print(MANUAL_CHECKLIST.format(credentials_id=credentials_id))
    return exit_code


def _create_webhook_endpoint(
    stripe_client: stripe.StripeClient,
    secrets_client: Any,
    credentials_id: str,
    credentials: dict[str, str],
    environment: str,
    webhook_url: str,
) -> None:
    """Create the endpoint and store its signing secret, which Stripe returns only when the endpoint is created."""
    endpoint = stripe_client.v1.webhook_endpoints.create(
        {
            'url': webhook_url,
            'enabled_events': [*WEBHOOK_EVENTS],
            # Events arrive in the endpoint's API version, which must be the one the API's
            # Stripe library reads. The ignore is needed because the library types this
            # parameter as a fixed list of versions but `stripe.api_version` as any string.
            'api_version': stripe.api_version,  # pyright: ignore[reportArgumentType]
            'description': f'PA Compact data system ({environment})',
            'metadata': {'environment': environment},
        }
    )
    try:
        secrets_client.put_secret_value(
            SecretId=credentials_id,
            SecretString=json.dumps({**credentials, 'webhook_secret': endpoint.secret}),
        )
    except Exception:
        # Without its secret the endpoint is useless, and Stripe won't show the secret again.
        # Deleting it lets the next run start over.
        stripe_client.v1.webhook_endpoints.delete(endpoint.id)
        raise
    print(
        f'Created {endpoint.id} for {webhook_url}, and put its signing secret in {credentials_id}.'
    )


def _correct_webhook_endpoint(
    stripe_client: stripe.StripeClient,
    endpoint: stripe.WebhookEndpoint,
    credentials: dict[str, str],
    credentials_id: str,
) -> int:
    """Turn the endpoint on and give it exactly the API's events; return 1 for what only a person can fix."""
    changes = []
    if set(endpoint.enabled_events) != set(WEBHOOK_EVENTS):
        changes.append(f'events {sorted(endpoint.enabled_events)} -> {WEBHOOK_EVENTS}')
    if endpoint.status != 'enabled':
        changes.append(f'status {endpoint.status} -> enabled')
    if changes:
        stripe_client.v1.webhook_endpoints.update(
            endpoint.id, {'enabled_events': [*WEBHOOK_EVENTS], 'disabled': False}
        )
        print(f'Changed {endpoint.id}: {"; ".join(changes)}.')
    else:
        print(f'{endpoint.id} already sends {endpoint.url} the events the API handles.')
    problems = []
    if endpoint.api_version != stripe.api_version:
        problems.append(
            f'{endpoint.id} sends events in API version {endpoint.api_version}, but the API reads '
            f'{stripe.api_version}.'
        )
    if not credentials.get('webhook_secret'):
        problems.append(f'{credentials_id} has no webhook_secret, and Stripe shows it only once.')
    if problems:
        print(*problems, sep='\n')
        print(f'Delete {endpoint.id} in the Dashboard and run this again to create it anew.')
        return 1
    return 0


def read_stripe_key(environment: str) -> str:
    """Take the key from STRIPE_API_KEY, or ask for it: prod takes only a live key, and every other environment a sandbox key."""
    key = os.environ.get('STRIPE_API_KEY') or getpass.getpass('Stripe key: ')
    is_live = key.startswith(LIVE_KEY_PREFIXES)
    if environment == 'prod' and not is_live:
        sys.exit('That is a sandbox key; prod takes a live-mode key.')
    if environment != 'prod' and is_live:
        sys.exit(f'That is a live-mode key; {environment} takes a sandbox key.')
    return key


if __name__ == '__main__':
    environment_name, environment_site_url = sys.argv[1], sys.argv[2]
    sys.exit(
        set_up_stripe_account(
            stripe.StripeClient(read_stripe_key(environment_name)),
            boto3.client('secretsmanager'),
            environment_name,
            environment_site_url,
        )
    )
