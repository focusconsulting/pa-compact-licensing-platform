"""The NCCPA client: against the local NCCPA mock for NCCPA's answers, and a stub transport for token handling and malformed bodies."""

import json
import logging
from collections.abc import AsyncGenerator, Callable
from datetime import datetime

import httpx
import pytest

from licensing_api.config import Settings
from licensing_api.nccpa import (
    CertificationStatus,
    NccpaCertificationStatusResponse,
    NccpaClient,
    NccpaError,
    create_nccpa_client,
)
from tests.conftest import TEST_SETTINGS

# PA IDs the local NCCPA mock (engineering/mocks/nccpa) answers for, each named for its answer.
_CERTIFIED_PA_ID = 1234560
_CERTIFIED_FIRST_NAME = 'Casey'
_LAPSED_PA_ID = 1234569
_CERTIFIED_WITHOUT_DATES_PA_ID = 1000020
_REVOKED_PA_ID = 1000029
_NCCPA_IN_MAINTENANCE_PA_ID = 1000033
_RATE_LIMITED_PA_ID = 1000044
_UNKNOWN_PA_ID = 1234567


@pytest.fixture
async def nccpa_mock_client() -> AsyncGenerator[NccpaClient]:
    client = create_nccpa_client(TEST_SETTINGS)
    yield client
    await client.aclose()


async def _fetch_certification_status(
    client: NccpaClient, pa_id: int
) -> NccpaCertificationStatusResponse:
    """Return NCCPA's answer for ``pa_id``, failing the test if NCCPA does not know the PA."""
    status = await client.get_certification_status(pa_id)
    assert isinstance(status, NccpaCertificationStatusResponse)
    return status


async def test_get_certification_status_returns_the_name_status_and_dates_of_a_certified_pa(
    nccpa_mock_client,
):
    status = await _fetch_certification_status(nccpa_mock_client, _CERTIFIED_PA_ID)

    assert status == NccpaCertificationStatusResponse.model_validate(
        {
            'paId': _CERTIFIED_PA_ID,
            'firstName': _CERTIFIED_FIRST_NAME,
            'lastName': 'Certified',
            'certificationStatus': CertificationStatus.CERTIFIED,
            'certificationDate': datetime(2010, 6, 1),
            'expirationDate': datetime(2028, 12, 31),
        }
    )


async def test_get_certification_status_returns_not_certified_for_a_pa_whose_certification_lapsed(
    nccpa_mock_client,
):
    status = await _fetch_certification_status(nccpa_mock_client, _LAPSED_PA_ID)

    assert (status.certification_status, status.expiration_date) == (
        CertificationStatus.NOT_CERTIFIED,
        datetime(2024, 12, 31),
    )


async def test_get_certification_status_returns_revoked_for_a_pa_whose_certification_was_revoked(
    nccpa_mock_client,
):
    status = await _fetch_certification_status(nccpa_mock_client, _REVOKED_PA_ID)

    assert status.certification_status is CertificationStatus.REVOKED


async def test_get_certification_status_returns_a_certified_pa_whose_dates_nccpa_left_out(
    nccpa_mock_client,
):
    status = await _fetch_certification_status(nccpa_mock_client, _CERTIFIED_WITHOUT_DATES_PA_ID)

    assert (status.certification_status, status.certification_date, status.expiration_date) == (
        CertificationStatus.CERTIFIED,
        None,
        None,
    )


async def test_get_certification_status_returns_none_for_a_pa_id_nccpa_does_not_know(
    nccpa_mock_client,
):
    assert await nccpa_mock_client.get_certification_status(_UNKNOWN_PA_ID) is None


@pytest.mark.parametrize(
    ('pa_id', 'status_code'),
    [
        pytest.param(_NCCPA_IN_MAINTENANCE_PA_ID, 503, id='maintenance'),
        pytest.param(_RATE_LIMITED_PA_ID, 429, id='rate_limited'),
    ],
)
async def test_get_certification_status_raises_nccpa_error_when_nccpa_answers_503_or_429(
    nccpa_mock_client, pa_id, status_code
):
    with pytest.raises(NccpaError) as raised:
        await nccpa_mock_client.get_certification_status(pa_id)

    assert str(raised.value) == f'NCCPA answered {status_code} to a certification request.'


@pytest.mark.parametrize(
    'pa_id', [0, -1, 2**31], ids=['zero', 'negative', 'one_more_than_32_bits_hold']
)
async def test_get_certification_status_raises_value_error_for_a_pa_id_that_is_not_a_positive_32_bit_integer_without_calling_nccpa(
    pa_id,
):
    def fail_if_called(request: httpx.Request) -> httpx.Response:
        raise AssertionError('NCCPA was called')

    with pytest.raises(ValueError) as raised:
        await _create_client_answered_by(fail_if_called).get_certification_status(pa_id)

    assert str(raised.value) == 'An NCCPA PA ID is a positive 32-bit integer.'


async def test_get_certification_status_sends_the_largest_32_bit_pa_id_to_nccpa():
    nccpa_stub = _NccpaStub(_token_response('first'), accepted={'first'})

    await _create_client_answered_by(nccpa_stub).get_certification_status(2**31 - 1)

    assert json.loads(nccpa_stub.requests[-1].content) == {'id': '2147483647'}


async def test_get_certification_status_raises_nccpa_error_when_nccpa_refuses_the_client_credentials():
    settings = Settings(nccpa_api_url=TEST_SETTINGS.nccpa_api_url, nccpa_client_id='someone-else')
    client = create_nccpa_client(settings)
    try:
        with pytest.raises(NccpaError) as raised:
            await client.get_certification_status(_CERTIFIED_PA_ID)
    finally:
        await client.aclose()

    assert str(raised.value) == 'NCCPA refused the client credentials (400).'


async def test_each_call_is_logged_with_its_operation_outcome_and_duration(
    nccpa_mock_client, caplog
):
    caplog.set_level(logging.INFO, logger='licensing_api.nccpa')

    await nccpa_mock_client.get_certification_status(_CERTIFIED_PA_ID)
    await nccpa_mock_client.get_certification_status(_UNKNOWN_PA_ID)

    calls = [(r.__dict__['operation'], r.__dict__['outcome']) for r in caplog.records]
    assert calls == [
        # The request for a bearer token, which the first call makes.
        ('grant', 'ok'),
        ('get_certification_status', 'ok'),
        ('get_certification_status', 'missing'),
    ]
    assert all(isinstance(r.__dict__['duration_ms'], int) for r in caplog.records)


async def test_the_log_of_a_certification_request_holds_neither_the_pa_id_nor_the_pas_name(
    nccpa_mock_client, caplog
):
    caplog.set_level(logging.INFO, logger='licensing_api.nccpa')

    status = await _fetch_certification_status(nccpa_mock_client, _CERTIFIED_PA_ID)

    assert status.first_name == _CERTIFIED_FIRST_NAME
    assert str(_CERTIFIED_PA_ID) not in caplog.text and _CERTIFIED_FIRST_NAME not in caplog.text


# The tests below use a stub in place of NCCPA, for what the local NCCPA mock does not do: expire
# or reject a bearer token, and send a body the client does not accept.

_TOKEN_PATH = '/oauth/token'
_CERTIFICATION_STATUS_PATH = '/CertificationStatus'

_CERTIFIED_STATUS_BODY: dict[str, object] = {
    'paId': _CERTIFIED_PA_ID,
    'firstName': _CERTIFIED_FIRST_NAME,
    'lastName': 'Certified',
    'certificationStatus': 'Certified',
    'expirationDate': '2028-12-31T00:00:00',
    'certificationDate': '2010-06-01T00:00:00',
}


def _token_response(bearer: str, expires_in: int = 3599) -> httpx.Response:
    """Build NCCPA's answer to a token request: the bearer token and the seconds until it expires."""
    return httpx.Response(
        200, json={'access_token': bearer, 'token_type': 'bearer', 'expires_in': expires_in}
    )


class _NccpaStub:
    """Stands in for NCCPA and records each request.

    It answers each token request with the next of ``token_responses``. It answers any other
    request with ``body`` when the request carries a bearer token in ``accepted``, and with 401
    otherwise.
    """

    def __init__(
        self,
        *token_responses: httpx.Response,
        accepted: set[str],
        body: dict[str, object] | None = None,
    ) -> None:
        self.token_responses = list(token_responses)
        self.accepted = accepted
        self.body = _CERTIFIED_STATUS_BODY if body is None else body
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path == _TOKEN_PATH:
            return self.token_responses.pop(0)
        if request.headers['Authorization'].removeprefix('Bearer ') in self.accepted:
            return httpx.Response(200, json=self.body)
        return httpx.Response(401)

    @property
    def requested_paths(self) -> list[str]:
        return [request.url.path for request in self.requests]


def _create_client_answered_by(handler: Callable[[httpx.Request], httpx.Response]) -> NccpaClient:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url='https://nccpa.test')
    return NccpaClient(http, client_id='id', client_secret='secret')


def _refuse_connection(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError('refused', request=request)


async def test_the_token_request_sends_the_client_credentials_as_form_fields():
    nccpa_stub = _NccpaStub(_token_response('first'), accepted={'first'})

    await _create_client_answered_by(nccpa_stub).get_certification_status(_CERTIFIED_PA_ID)

    token_request = nccpa_stub.requests[0]
    assert token_request.url.path == _TOKEN_PATH
    assert dict(httpx.QueryParams(token_request.content.decode())) == {
        'grant_type': 'client_credentials',
        'client_id': 'id',
        'client_secret': 'secret',
    }
    assert 'Authorization' not in token_request.headers


async def test_the_certification_request_posts_the_pa_id_as_a_string_with_the_bearer_token():
    nccpa_stub = _NccpaStub(_token_response('first'), accepted={'first'})

    await _create_client_answered_by(nccpa_stub).get_certification_status(_CERTIFIED_PA_ID)

    certification_request = nccpa_stub.requests[-1]
    assert (certification_request.method, certification_request.url.path) == (
        'POST',
        _CERTIFICATION_STATUS_PATH,
    )
    assert certification_request.headers['Content-Type'] == 'application/json'
    assert certification_request.headers['Authorization'] == 'Bearer first'
    assert json.loads(certification_request.content) == {'id': str(_CERTIFIED_PA_ID)}


async def test_a_token_response_with_nccpas_issued_and_expires_fields_is_accepted():
    """NCCPA's token response carries two fields beyond the standard ones, which the client must not reject."""
    times = {
        '.issued': 'Wed, 21 Dec 2016 19:15:25 GMT',
        '.expires': 'Wed, 21 Dec 2016 20:15:25 GMT',
    }
    token_response = httpx.Response(
        200, json={'access_token': 'first', 'token_type': 'bearer', 'expires_in': 3599, **times}
    )
    nccpa_stub = _NccpaStub(token_response, accepted={'first'})

    status = await _create_client_answered_by(nccpa_stub).get_certification_status(_CERTIFIED_PA_ID)

    assert isinstance(status, NccpaCertificationStatusResponse)
    assert nccpa_stub.requests[-1].headers['Authorization'] == 'Bearer first'


async def test_a_second_call_reuses_the_bearer_token_without_requesting_another():
    nccpa_stub = _NccpaStub(_token_response('first'), accepted={'first'})
    client = _create_client_answered_by(nccpa_stub)

    await client.get_certification_status(_CERTIFIED_PA_ID)
    await client.get_certification_status(_CERTIFIED_PA_ID)

    assert nccpa_stub.requested_paths == [
        _TOKEN_PATH,
        _CERTIFICATION_STATUS_PATH,
        _CERTIFICATION_STATUS_PATH,
    ]


async def test_a_bearer_token_within_a_minute_of_expiring_is_replaced_before_the_next_call():
    # NCCPA says the first token expires in 60 seconds, which is already within a minute.
    nccpa_stub = _NccpaStub(
        _token_response('first', expires_in=60),
        _token_response('second'),
        accepted={'first', 'second'},
    )
    client = _create_client_answered_by(nccpa_stub)

    await client.get_certification_status(_CERTIFIED_PA_ID)
    await client.get_certification_status(_CERTIFIED_PA_ID)

    assert nccpa_stub.requested_paths == [
        _TOKEN_PATH,
        _CERTIFICATION_STATUS_PATH,
        _TOKEN_PATH,
        _CERTIFICATION_STATUS_PATH,
    ]
    assert nccpa_stub.requests[-1].headers['Authorization'] == 'Bearer second'


async def test_a_call_answered_401_is_retried_once_with_a_new_bearer_token():
    nccpa_stub = _NccpaStub(
        _token_response('revoked'), _token_response('fresh'), accepted={'fresh'}
    )

    status = await _create_client_answered_by(nccpa_stub).get_certification_status(_CERTIFIED_PA_ID)

    assert isinstance(status, NccpaCertificationStatusResponse)
    assert nccpa_stub.requested_paths == [
        _TOKEN_PATH,
        _CERTIFICATION_STATUS_PATH,
        _TOKEN_PATH,
        _CERTIFICATION_STATUS_PATH,
    ]


async def test_a_call_answered_401_twice_raises_nccpa_error():
    nccpa_stub = _NccpaStub(
        _token_response('revoked'), _token_response('also-revoked'), accepted=set()
    )

    with pytest.raises(NccpaError) as raised:
        await _create_client_answered_by(nccpa_stub).get_certification_status(_CERTIFIED_PA_ID)

    assert str(raised.value) == 'NCCPA answered 401 to a certification request.'


async def test_get_bearer_token_returns_the_current_token_when_the_rejected_one_was_already_replaced():
    """Two calls at once can both be answered 401 for the same token. The second to ask for a replacement gets the one the first fetched, so NCCPA is asked for a token once."""
    nccpa_stub = _NccpaStub(_token_response('fresh'), accepted={'fresh'})
    client = _create_client_answered_by(nccpa_stub)
    current = await client._get_bearer_token()

    assert await client._get_bearer_token(rejected='revoked') == current
    assert nccpa_stub.requested_paths == [_TOKEN_PATH]


async def test_a_response_with_null_for_a_field_that_may_only_be_left_out_raises_nccpa_error():
    """NCCPA's API document lets ``paId`` be absent but not null."""
    body = {**_CERTIFIED_STATUS_BODY, 'paId': None}
    nccpa_stub = _NccpaStub(_token_response('first'), accepted={'first'}, body=body)

    with pytest.raises(NccpaError) as raised:
        await _create_client_answered_by(nccpa_stub).get_certification_status(_CERTIFIED_PA_ID)

    assert str(raised.value) == (
        'NCCPA sent a NccpaCertificationStatusResponse the client rejects: paId (value_error).'
    )


async def test_a_certification_status_nccpas_api_document_does_not_list_raises_nccpa_error():
    body = {**_CERTIFIED_STATUS_BODY, 'certificationStatus': 'Certified - Pending'}
    nccpa_stub = _NccpaStub(_token_response('first'), accepted={'first'}, body=body)

    with pytest.raises(NccpaError) as raised:
        await _create_client_answered_by(nccpa_stub).get_certification_status(_CERTIFIED_PA_ID)

    assert str(raised.value) == (
        'NCCPA sent a NccpaCertificationStatusResponse the client rejects: '
        'certificationStatus (enum).'
    )


@pytest.mark.parametrize(
    'body',
    [
        pytest.param({}, id='an_empty_object'),
        pytest.param(
            {k: v for k, v in _CERTIFIED_STATUS_BODY.items() if k != 'certificationStatus'},
            id='every_field_but_the_status',
        ),
    ],
)
async def test_an_answer_that_leaves_the_certification_status_out_raises_nccpa_error(body):
    """NCCPA's API document lets ``certificationStatus`` be absent; the client does not."""
    nccpa_stub = _NccpaStub(_token_response('first'), accepted={'first'}, body=body)

    with pytest.raises(NccpaError) as raised:
        await _create_client_answered_by(nccpa_stub).get_certification_status(_CERTIFIED_PA_ID)

    assert str(raised.value) == (
        'NCCPA sent a NccpaCertificationStatusResponse the client rejects: '
        'certificationStatus (missing).'
    )


async def test_an_answer_with_null_for_the_certification_status_raises_nccpa_error():
    """NCCPA's API document lets ``certificationStatus`` be null; the client does not."""
    body = {**_CERTIFIED_STATUS_BODY, 'certificationStatus': None}
    nccpa_stub = _NccpaStub(_token_response('first'), accepted={'first'}, body=body)

    with pytest.raises(NccpaError) as raised:
        await _create_client_answered_by(nccpa_stub).get_certification_status(_CERTIFIED_PA_ID)

    assert str(raised.value) == (
        'NCCPA sent a NccpaCertificationStatusResponse the client rejects: '
        'certificationStatus (enum).'
    )


async def test_an_answer_with_a_certification_status_and_no_other_field_is_returned():
    body: dict[str, object] = {'certificationStatus': 'Not Certified'}
    nccpa_stub = _NccpaStub(_token_response('first'), accepted={'first'}, body=body)

    status = await _create_client_answered_by(nccpa_stub).get_certification_status(_CERTIFIED_PA_ID)

    assert status is not None and status.model_dump() == {
        'pa_id': None,
        'first_name': None,
        'last_name': None,
        'certification_status': CertificationStatus.NOT_CERTIFIED,
        'expiration_date': None,
        'certification_date': None,
    }


async def test_a_connection_failure_raises_nccpa_error():
    with pytest.raises(NccpaError) as raised:
        await _create_client_answered_by(_refuse_connection).get_certification_status(
            _CERTIFIED_PA_ID
        )

    # 'grant' is the request for a bearer token, the first request the client makes.
    assert str(raised.value) == 'NCCPA grant call failed: ConnectError.'


async def test_a_connection_failure_is_logged_as_failed_with_the_kind_of_error(caplog):
    with pytest.raises(NccpaError):
        await _create_client_answered_by(_refuse_connection).get_certification_status(
            _CERTIFIED_PA_ID
        )

    (log,) = caplog.records
    assert (log.__dict__['operation'], log.__dict__['outcome'], log.__dict__['error']) == (
        'grant',
        'failed',
        'ConnectError',
    )


async def test_a_rejected_response_raises_and_logs_each_field_and_reason_but_no_values(caplog):
    body = {**_CERTIFIED_STATUS_BODY, 'ssn': '123-45-6789', 'paId': 'not-a-number'}
    nccpa_stub = _NccpaStub(_token_response('first'), accepted={'first'}, body=body)

    with pytest.raises(NccpaError) as raised:
        await _create_client_answered_by(nccpa_stub).get_certification_status(_CERTIFIED_PA_ID)

    rejected = ['paId (int_parsing)', 'ssn (extra_forbidden)']
    model = 'NccpaCertificationStatusResponse'
    assert str(raised.value) == f'NCCPA sent a {model} the client rejects: {", ".join(rejected)}.'
    # The validation error that caused this one holds the response's values, so it must not be attached.
    assert raised.value.__cause__ is None and raised.value.__suppress_context__
    (log,) = [r for r in caplog.records if r.getMessage() == 'NCCPA body rejected']
    assert (log.__dict__['model'], log.__dict__['rejected_fields']) == (model, rejected)
    assert '123-45-6789' not in caplog.text and _CERTIFIED_FIRST_NAME not in caplog.text


async def test_a_token_response_without_an_access_token_raises_nccpa_error():
    def answer_without_access_token(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={'token_type': 'bearer', 'expires_in': 3599})

    with pytest.raises(NccpaError) as raised:
        await _create_client_answered_by(answer_without_access_token).get_certification_status(
            _CERTIFIED_PA_ID
        )

    # _Grant is the client's model of a token response.
    assert str(raised.value) == 'NCCPA sent a _Grant the client rejects: access_token (missing).'
