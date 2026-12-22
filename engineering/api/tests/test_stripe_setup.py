"""`just stripe-setup` leaves one webhook endpoint with the API's events, and its signing secret in Secrets Manager."""

import json
from types import SimpleNamespace

import pytest
import stripe

from scripts.stripe_setup import WEBHOOK_EVENTS, read_stripe_key, set_up_stripe_account

_SITE_URL = 'https://site.example.org'
_WEBHOOK_URL = 'https://site.example.org/api/webhooks/stripe'
_SECRET_ID = 'staging-stripe-credentials'


class _FakeWebhookEndpoints:
    def __init__(self, endpoints: list[SimpleNamespace]):
        self.endpoints = endpoints
        self.created: list[dict] = []
        self.updated: list[tuple[str, dict]] = []
        self.deleted: list[str] = []

    def list(self):
        return SimpleNamespace(auto_paging_iter=lambda: iter(self.endpoints))

    def create(self, params: dict):
        self.created.append(params)
        endpoint = _make_endpoint(id=f'we_{len(self.created)}', secret='whsec_new')
        self.endpoints.append(endpoint)
        return endpoint

    def update(self, endpoint_id: str, params: dict):
        self.updated.append((endpoint_id, params))

    def delete(self, endpoint_id: str):
        self.deleted.append(endpoint_id)
        self.endpoints = [endpoint for endpoint in self.endpoints if endpoint.id != endpoint_id]


class _FakeSecretsManager:
    def __init__(self, value: dict, fail_put: bool = False):
        self.value = value
        self.fail_put = fail_put

    def get_secret_value(self, SecretId: str):
        assert SecretId == _SECRET_ID
        return {'SecretString': json.dumps(self.value)}

    def put_secret_value(self, SecretId: str, SecretString: str):
        assert SecretId == _SECRET_ID
        if self.fail_put:
            raise RuntimeError('AccessDenied')
        self.value = json.loads(SecretString)


def _make_endpoint(**fields) -> SimpleNamespace:
    return SimpleNamespace(
        **{
            'id': 'we_existing',
            'url': _WEBHOOK_URL,
            'enabled_events': WEBHOOK_EVENTS,
            'status': 'enabled',
            'api_version': stripe.api_version,
            'secret': None,
            **fields,
        }
    )


def _make_stripe_client(endpoints: _FakeWebhookEndpoints) -> SimpleNamespace:
    return SimpleNamespace(v1=SimpleNamespace(webhook_endpoints=endpoints))


def _run_setup(endpoints: _FakeWebhookEndpoints, secrets: _FakeSecretsManager) -> int:
    return set_up_stripe_account(_make_stripe_client(endpoints), secrets, 'staging', _SITE_URL)  # type: ignore[arg-type]


def test_an_account_with_no_endpoint_gets_one_with_only_the_api_events_and_its_secret_stored():
    endpoints = _FakeWebhookEndpoints(
        [_make_endpoint(id='we_other', url='https://elsewhere.example.org/hook')]
    )
    secrets = _FakeSecretsManager({'secret_key': 'rk_test_kept', 'webhook_secret': ''})

    assert _run_setup(endpoints, secrets) == 0

    assert endpoints.created == [
        {
            'url': _WEBHOOK_URL,
            'enabled_events': WEBHOOK_EVENTS,
            'api_version': stripe.api_version,
            'description': 'PA Compact data system (staging)',
            'metadata': {'environment': 'staging'},
        }
    ]
    assert secrets.value == {'secret_key': 'rk_test_kept', 'webhook_secret': 'whsec_new'}


def test_a_second_run_creates_and_changes_nothing():
    endpoints = _FakeWebhookEndpoints([])
    secrets = _FakeSecretsManager({'secret_key': '', 'webhook_secret': ''})
    _run_setup(endpoints, secrets)
    stored_after_first_run = dict(secrets.value)

    assert _run_setup(endpoints, secrets) == 0

    assert (len(endpoints.created), endpoints.updated, secrets.value) == (
        1,
        [],
        stored_after_first_run,
    )


def test_an_endpoint_is_deleted_when_its_secret_cannot_be_stored():
    endpoints = _FakeWebhookEndpoints([])
    secrets = _FakeSecretsManager({'secret_key': '', 'webhook_secret': ''}, fail_put=True)

    with pytest.raises(RuntimeError):
        _run_setup(endpoints, secrets)

    assert (endpoints.deleted, endpoints.endpoints) == (['we_1'], [])


@pytest.mark.parametrize(
    'drift',
    [
        {'enabled_events': ['checkout.session.completed', 'charge.refunded']},
        {'status': 'disabled'},
    ],
    ids=['other events', 'disabled'],
)
def test_an_endpoint_with_other_events_or_turned_off_is_corrected_in_place(drift):
    endpoints = _FakeWebhookEndpoints([_make_endpoint(**drift)])
    secrets = _FakeSecretsManager({'secret_key': '', 'webhook_secret': 'whsec_stored'})

    assert _run_setup(endpoints, secrets) == 0

    assert (endpoints.created, endpoints.updated) == (
        [],
        [('we_existing', {'enabled_events': WEBHOOK_EVENTS, 'disabled': False})],
    )


@pytest.mark.parametrize(
    ('endpoint_fields', 'stored_secret'),
    [
        ({'api_version': '2024-06-20'}, 'whsec_stored'),
        ({}, ''),
    ],
    ids=['older api version', 'secret missing from secrets manager'],
)
def test_an_endpoint_only_a_person_can_fix_exits_1_and_is_left_alone(
    endpoint_fields, stored_secret
):
    endpoints = _FakeWebhookEndpoints([_make_endpoint(**endpoint_fields)])
    secrets = _FakeSecretsManager({'secret_key': '', 'webhook_secret': stored_secret})

    assert _run_setup(endpoints, secrets) == 1

    assert (endpoints.created, endpoints.updated, endpoints.deleted) == ([], [], [])


def test_two_endpoints_for_the_same_url_exit_1_and_nothing_changes():
    endpoints = _FakeWebhookEndpoints([_make_endpoint(id='we_a'), _make_endpoint(id='we_b')])
    secrets = _FakeSecretsManager({'secret_key': '', 'webhook_secret': 'whsec_stored'})

    assert _run_setup(endpoints, secrets) == 1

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
    ids=['live key in prod', 'sandbox key in staging'],
)
def test_a_live_key_in_prod_or_a_sandbox_key_elsewhere_is_returned(monkeypatch, environment, key):
    monkeypatch.setenv('STRIPE_API_KEY', key)

    assert read_stripe_key(environment) == key
