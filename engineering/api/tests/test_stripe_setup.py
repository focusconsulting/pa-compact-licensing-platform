"""`just stripe-setup` leaves one webhook endpoint with the API's events, and its signing secret in Secrets Manager."""

import json
from types import SimpleNamespace

import pytest
import stripe

from scripts.stripe_setup import WEBHOOK_EVENTS, read_stripe_key, set_up_stripe_account

_SITE_URL = 'https://site.example.org'
_WEBHOOK_URL = 'https://site.example.org/api/webhooks/stripe'
_STRIPE_CREDENTIALS_SECRET_ID = 'staging-stripe-credentials'


class _FakeWebhookEndpoints:
    """Stands in for the webhook endpoints of a Stripe account, with the methods of the Stripe client that the script calls. It keeps what the script created, updated and deleted."""

    def __init__(self, endpoints: list[SimpleNamespace]) -> None:
        self.endpoints = endpoints
        self.created: list[dict] = []
        self.updated: list[tuple[str, dict]] = []
        self.deleted: list[str] = []

    def list(self) -> SimpleNamespace:
        return SimpleNamespace(auto_paging_iter=lambda: iter(self.endpoints))

    def create(self, params: dict) -> SimpleNamespace:
        """Add an endpoint and return it with its signing secret, which Stripe gives only when it creates one."""
        self.created.append(params)
        endpoint = _make_webhook_endpoint(id=f'we_{len(self.created)}', secret='whsec_new')
        self.endpoints.append(endpoint)
        return endpoint

    def update(self, endpoint_id: str, params: dict) -> None:
        self.updated.append((endpoint_id, params))

    def delete(self, endpoint_id: str) -> None:
        self.deleted.append(endpoint_id)
        self.endpoints = [endpoint for endpoint in self.endpoints if endpoint.id != endpoint_id]


class _FakeSecretsManager:
    """Stands in for the AWS Secrets Manager client, holding the one secret with the Stripe credentials. With ``put_fails``, storing a new value raises."""

    def __init__(self, stored_credentials: dict, put_fails: bool = False) -> None:
        self.stored_credentials = stored_credentials
        self.put_fails = put_fails

    # The argument names are those of the AWS client's methods.
    def get_secret_value(self, SecretId: str) -> dict[str, str]:
        assert SecretId == _STRIPE_CREDENTIALS_SECRET_ID
        return {'SecretString': json.dumps(self.stored_credentials)}

    def put_secret_value(self, SecretId: str, SecretString: str) -> None:
        assert SecretId == _STRIPE_CREDENTIALS_SECRET_ID
        if self.put_fails:
            raise RuntimeError('AccessDenied')
        self.stored_credentials = json.loads(SecretString)


def _make_webhook_endpoint(**field_overrides: object) -> SimpleNamespace:
    """Return an endpoint as Stripe lists it: by default an enabled one at the API's webhook URL, with the API's events and this Stripe library's API version. Stripe lists no signing secret."""
    return SimpleNamespace(
        **{
            'id': 'we_existing',
            'url': _WEBHOOK_URL,
            'enabled_events': WEBHOOK_EVENTS,
            'status': 'enabled',
            'api_version': stripe.api_version,
            'secret': None,
            **field_overrides,
        }
    )


def _make_stripe_client(endpoints: _FakeWebhookEndpoints) -> SimpleNamespace:
    return SimpleNamespace(v1=SimpleNamespace(webhook_endpoints=endpoints))


def _run_stripe_setup_for_staging(
    endpoints: _FakeWebhookEndpoints, secrets_manager: _FakeSecretsManager
) -> int:
    """Run the setup against the fakes for the staging environment, and return its exit code."""
    # The fake stands in for the Stripe client, whose type it does not share.
    return set_up_stripe_account(
        _make_stripe_client(endpoints),  # type: ignore[arg-type]
        secrets_manager,
        'staging',
        _SITE_URL,
    )


def test_an_account_with_no_endpoint_for_the_site_gets_one_with_the_api_events_and_its_secret_is_stored():
    # The account's one endpoint belongs to another site.
    endpoints = _FakeWebhookEndpoints(
        [_make_webhook_endpoint(id='we_other', url='https://elsewhere.example.org/hook')]
    )
    secrets_manager = _FakeSecretsManager({'secret_key': 'rk_test_kept', 'webhook_secret': ''})

    assert _run_stripe_setup_for_staging(endpoints, secrets_manager) == 0

    assert endpoints.created == [
        {
            'url': _WEBHOOK_URL,
            'enabled_events': WEBHOOK_EVENTS,
            'api_version': stripe.api_version,
            'description': 'PA Compact data system (staging)',
            'metadata': {'environment': 'staging'},
        }
    ]
    assert secrets_manager.stored_credentials == {
        'secret_key': 'rk_test_kept',
        'webhook_secret': 'whsec_new',
    }


def test_a_second_run_creates_and_changes_nothing():
    endpoints = _FakeWebhookEndpoints([])
    secrets_manager = _FakeSecretsManager({'secret_key': '', 'webhook_secret': ''})
    _run_stripe_setup_for_staging(endpoints, secrets_manager)
    credentials_after_first_run = dict(secrets_manager.stored_credentials)

    assert _run_stripe_setup_for_staging(endpoints, secrets_manager) == 0

    assert (len(endpoints.created), endpoints.updated, secrets_manager.stored_credentials) == (
        1,
        [],
        credentials_after_first_run,
    )


def test_an_endpoint_is_deleted_when_its_secret_cannot_be_stored():
    endpoints = _FakeWebhookEndpoints([])
    secrets_manager = _FakeSecretsManager({'secret_key': '', 'webhook_secret': ''}, put_fails=True)

    with pytest.raises(RuntimeError):
        _run_stripe_setup_for_staging(endpoints, secrets_manager)

    assert (endpoints.deleted, endpoints.endpoints) == (['we_1'], [])


@pytest.mark.parametrize(
    'changed_endpoint_fields',
    [
        {'enabled_events': ['checkout.session.completed', 'charge.refunded']},
        {'status': 'disabled'},
    ],
    ids=['other_events', 'disabled'],
)
def test_an_endpoint_with_other_events_or_turned_off_is_corrected_in_place(
    changed_endpoint_fields,
):
    endpoints = _FakeWebhookEndpoints([_make_webhook_endpoint(**changed_endpoint_fields)])
    secrets_manager = _FakeSecretsManager({'secret_key': '', 'webhook_secret': 'whsec_stored'})

    assert _run_stripe_setup_for_staging(endpoints, secrets_manager) == 0

    assert (endpoints.created, endpoints.updated) == (
        [],
        [('we_existing', {'enabled_events': WEBHOOK_EVENTS, 'disabled': False})],
    )


def test_an_endpoint_on_an_older_stripe_api_version_exits_1_and_is_left_alone():
    # The script reports an endpoint that sends events in another API version and changes nothing.
    endpoints = _FakeWebhookEndpoints([_make_webhook_endpoint(api_version='2024-06-20')])
    secrets_manager = _FakeSecretsManager({'secret_key': '', 'webhook_secret': 'whsec_stored'})

    assert _run_stripe_setup_for_staging(endpoints, secrets_manager) == 1

    assert (endpoints.created, endpoints.updated, endpoints.deleted) == ([], [], [])


def test_an_endpoint_whose_signing_secret_is_not_stored_exits_1_and_is_left_alone():
    # Stripe gives a signing secret only when it creates the endpoint, so it cannot be read again.
    endpoints = _FakeWebhookEndpoints([_make_webhook_endpoint()])
    secrets_manager = _FakeSecretsManager({'secret_key': '', 'webhook_secret': ''})

    assert _run_stripe_setup_for_staging(endpoints, secrets_manager) == 1

    assert (endpoints.created, endpoints.updated, endpoints.deleted) == ([], [], [])


def test_two_endpoints_for_the_same_url_exit_1_and_nothing_changes():
    endpoints = _FakeWebhookEndpoints(
        [_make_webhook_endpoint(id='we_a'), _make_webhook_endpoint(id='we_b')]
    )
    secrets_manager = _FakeSecretsManager({'secret_key': '', 'webhook_secret': 'whsec_stored'})

    assert _run_stripe_setup_for_staging(endpoints, secrets_manager) == 1

    assert (endpoints.created, endpoints.updated, endpoints.deleted) == ([], [], [])


def test_a_live_key_is_refused_outside_prod(monkeypatch):
    monkeypatch.setenv('STRIPE_API_KEY', 'rk_live_abc')

    with pytest.raises(SystemExit, match='live-mode key; staging takes a sandbox key'):
        read_stripe_key('staging')


def test_a_sandbox_key_is_refused_in_prod(monkeypatch):
    monkeypatch.setenv('STRIPE_API_KEY', 'rk_test_abc')

    with pytest.raises(SystemExit, match='sandbox key; prod takes a live-mode key'):
        read_stripe_key('prod')


@pytest.mark.parametrize(
    ('environment', 'key'),
    [('prod', 'rk_live_abc'), ('staging', 'rk_test_abc')],
    ids=['live_key_in_prod', 'sandbox_key_in_staging'],
)
def test_a_live_key_in_prod_or_a_sandbox_key_elsewhere_is_returned(monkeypatch, environment, key):
    monkeypatch.setenv('STRIPE_API_KEY', key)

    assert read_stripe_key(environment) == key
