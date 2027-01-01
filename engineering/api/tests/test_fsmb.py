"""The FSMB client: against the local FSMB mock for FSMB's answers, and a stub transport for token handling and malformed bodies."""

import json
import logging
from collections.abc import AsyncGenerator, Callable
from datetime import UTC, date, datetime

import httpx
import pytest

from licensing_api.config import Settings
from licensing_api.fsmb import (
    REPORT_NOT_READY,
    BoardActionStatus,
    FsmbClient,
    FsmbError,
    FsmbPhysicianSearchResults,
    FsmbReport,
    create_fsmb_client,
    get_fid_of_single_match,
)
from tests.conftest import TEST_SETTINGS
from tests.log_helpers import render_messages_and_extra_fields

# FIDs the local FSMB mock (engineering/mocks/fsmb) answers for, each named for its answer.
_ALERTED_FID = '999999915'
_ALERTED_LAST_NAME = 'Testermancho'
_REPORT_NOT_READY_FID = '999999931'
_FSMB_UNAVAILABLE_FID = '999999949'
_FID_NOT_ON_ROSTER = '123456789'
_FID_FOUND_BY_NAME_AND_BIRTH_DATE = '999999907'


@pytest.fixture
async def fsmb_mock_client() -> AsyncGenerator[FsmbClient]:
    """Yield an FSMB client that calls the local FSMB mock, and close it after the test."""
    client = create_fsmb_client(TEST_SETTINGS)
    yield client
    await client.aclose()


async def test_get_current_report_returns_the_report_of_a_roster_member(fsmb_mock_client):
    report = await fsmb_mock_client.get_current_report(_ALERTED_FID)

    assert isinstance(report, FsmbReport)
    assert (report.fid, report.board_action_status) == (_ALERTED_FID, BoardActionStatus.ALERTED)


async def test_get_current_report_returns_report_not_ready_while_fsmb_has_no_report_to_give(
    fsmb_mock_client,
):
    assert await fsmb_mock_client.get_current_report(_REPORT_NOT_READY_FID) is REPORT_NOT_READY


async def test_get_current_report_returns_none_for_an_fid_not_on_the_roster(fsmb_mock_client):
    assert await fsmb_mock_client.get_current_report(_FID_NOT_ON_ROSTER) is None


@pytest.mark.parametrize(
    'fid',
    ['12345678', '1234567890', 'abcdefghi', '12345678 '],
    ids=['eight_digits', 'ten_digits', 'nine_letters', 'eight_digits_and_a_space'],
)
async def test_get_current_report_raises_value_error_for_an_fid_that_is_not_nine_digits_without_calling_fsmb(
    fid,
):
    def _fail_because_fsmb_was_called(request: httpx.Request) -> httpx.Response:
        raise AssertionError('FSMB was called')

    with pytest.raises(ValueError) as raised:
        await _create_client_answered_by(_fail_because_fsmb_was_called).get_current_report(fid)

    assert str(raised.value) == 'An FID is nine digits.'


async def test_get_current_report_raises_fsmb_error_when_fsmb_answers_503(fsmb_mock_client):
    with pytest.raises(FsmbError) as raised:
        await fsmb_mock_client.get_current_report(_FSMB_UNAVAILABLE_FID)

    assert str(raised.value) == 'FSMB answered 503 to a report request.'


async def test_get_current_report_raises_fsmb_error_when_fsmb_refuses_the_client_credentials():
    settings = Settings(fsmb_api_url=TEST_SETTINGS.fsmb_api_url, fsmb_client_id='someone-else')
    client = create_fsmb_client(settings)
    try:
        with pytest.raises(FsmbError) as raised:
            await client.get_current_report(_ALERTED_FID)
    finally:
        await client.aclose()

    assert str(raised.value) == 'FSMB refused the client credentials (400).'


async def test_each_call_is_logged_with_its_operation_outcome_and_duration(
    fsmb_mock_client, caplog
):
    caplog.set_level(logging.INFO, logger='licensing_api.fsmb')

    await fsmb_mock_client.get_current_report(_ALERTED_FID)
    await fsmb_mock_client.get_current_report(_REPORT_NOT_READY_FID)
    await fsmb_mock_client.get_current_report(_FID_NOT_ON_ROSTER)

    calls = [(r.__dict__['operation'], r.__dict__['outcome']) for r in caplog.records]
    assert calls == [
        # The request for a bearer token, which the first call makes.
        ('grant', 'ok'),
        ('get_current_report', 'ok'),
        ('get_current_report', 'not_ready'),
        ('get_current_report', 'missing'),
    ]
    assert all(isinstance(r.__dict__['duration_ms'], int) for r in caplog.records)


async def test_the_log_of_a_report_request_holds_neither_the_fid_nor_the_physicians_name(
    fsmb_mock_client, caplog
):
    caplog.set_level(logging.INFO, logger='licensing_api.fsmb')

    report = await fsmb_mock_client.get_current_report(_ALERTED_FID)

    assert isinstance(report, FsmbReport)
    assert report.names.legal.last_name == _ALERTED_LAST_NAME
    logged = render_messages_and_extra_fields(caplog.records)
    assert _ALERTED_FID not in logged
    assert _ALERTED_LAST_NAME not in logged


# The tests from here to the search tests use a stub in place of FSMB, for what the local FSMB
# mock does not do: expire or reject a bearer token, and send a body the client does not accept.

_CUSTOMER_KEY = 'me'
_TOKEN_PATH = '/connect/token'
_REPORT_PATH = f'/v1/rosters/{_CUSTOMER_KEY}/members/{_ALERTED_FID}/reports/current/data'
_SEARCH_PATH = f'/v2/rosters/{_CUSTOMER_KEY}/search'

_CLEARED_REPORT_BODY: dict[str, object] = {
    'fid': _ALERTED_FID,
    'reportId': 1,
    'asOfDateTimeUtc': '2023-01-18T19:13:07',
    'boardActionStatus': 'Cleared',
    'names': {'legal': {'lastName': _ALERTED_LAST_NAME, 'reportDate': '2022-07-25T00:00:00'}},
}


def _build_token_response(bearer: str, expires_in: int = 3600) -> httpx.Response:
    """Build FSMB's answer to a token request: the bearer token and the seconds until it expires."""
    body = {'expires_in': expires_in, 'token_type': 'Bearer', 'scope': 'pdc.member_read'}
    return httpx.Response(200, json={'access_token': bearer, **body})


class _FsmbStub:
    """Stands in for FSMB and records each request.

    It answers each token request with the next of ``token_responses``. It answers any other
    request with ``answer_body`` when the request carries a bearer token in ``accepted_bearer_tokens``, and with 401
    otherwise.
    """

    def __init__(
        self,
        *token_responses: httpx.Response,
        accepted_bearer_tokens: set[str],
        answer_body: dict[str, object] = _CLEARED_REPORT_BODY,
    ) -> None:
        self.token_responses = list(token_responses)
        self.accepted_bearer_tokens = accepted_bearer_tokens
        self.answer_body = answer_body
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path == _TOKEN_PATH:
            return self.token_responses.pop(0)
        if request.headers['Authorization'].removeprefix('Bearer ') in self.accepted_bearer_tokens:
            return httpx.Response(200, json=self.answer_body)
        return httpx.Response(401)

    @property
    def requested_paths(self) -> list[str]:
        """Return the path of each request received, in order."""
        return [request.url.path for request in self.requests]


def _create_client_answered_by(
    handler: Callable[[httpx.Request], httpx.Response], customer_key: str = _CUSTOMER_KEY
) -> FsmbClient:
    """Build an FSMB client whose every request ``handler`` answers in place of FSMB."""
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url='https://fsmb.test')
    return FsmbClient(http, client_id='id', client_secret='secret', customer_key=customer_key)


def _refuse_connection(request: httpx.Request) -> httpx.Response:
    """Answer any request as a server that cannot be reached does."""
    raise httpx.ConnectError('refused', request=request)


async def test_the_token_request_sends_the_client_credentials_and_scopes_as_form_fields():
    fsmb_stub = _FsmbStub(_build_token_response('first'), accepted_bearer_tokens={'first'})

    await _create_client_answered_by(fsmb_stub).get_current_report(_ALERTED_FID)

    token_request = fsmb_stub.requests[0]
    assert token_request.url.path == _TOKEN_PATH
    assert dict(httpx.QueryParams(token_request.content.decode())) == {
        'grant_type': 'client_credentials',
        'client_id': 'id',
        'client_secret': 'secret',
        'scope': 'pdc.member_read pdc.search',
    }
    assert 'Authorization' not in token_request.headers


async def test_a_second_call_reuses_the_bearer_token_without_requesting_another():
    fsmb_stub = _FsmbStub(_build_token_response('first'), accepted_bearer_tokens={'first'})
    client = _create_client_answered_by(fsmb_stub)

    await client.get_current_report(_ALERTED_FID)
    await client.get_current_report(_ALERTED_FID)

    assert fsmb_stub.requested_paths == [_TOKEN_PATH, _REPORT_PATH, _REPORT_PATH]


async def test_a_bearer_token_within_a_minute_of_expiring_is_replaced_before_the_next_call():
    # FSMB says the first token expires in 60 seconds, which is already within a minute.
    fsmb_stub = _FsmbStub(
        _build_token_response('first', expires_in=60),
        _build_token_response('second'),
        accepted_bearer_tokens={'first', 'second'},
    )
    client = _create_client_answered_by(fsmb_stub)

    await client.get_current_report(_ALERTED_FID)
    await client.get_current_report(_ALERTED_FID)

    assert fsmb_stub.requested_paths == [_TOKEN_PATH, _REPORT_PATH, _TOKEN_PATH, _REPORT_PATH]
    assert fsmb_stub.requests[-1].headers['Authorization'] == 'Bearer second'


async def test_a_call_answered_401_is_retried_once_with_a_new_bearer_token():
    fsmb_stub = _FsmbStub(
        _build_token_response('revoked'),
        _build_token_response('fresh'),
        accepted_bearer_tokens={'fresh'},
    )

    report = await _create_client_answered_by(fsmb_stub).get_current_report(_ALERTED_FID)

    assert isinstance(report, FsmbReport)
    assert fsmb_stub.requested_paths == [_TOKEN_PATH, _REPORT_PATH, _TOKEN_PATH, _REPORT_PATH]


async def test_a_call_answered_401_twice_raises_fsmb_error():
    fsmb_stub = _FsmbStub(
        _build_token_response('revoked'),
        _build_token_response('also-revoked'),
        accepted_bearer_tokens=set(),
    )

    with pytest.raises(FsmbError) as raised:
        await _create_client_answered_by(fsmb_stub).get_current_report(_ALERTED_FID)

    assert str(raised.value) == 'FSMB answered 401 to a report request.'
    assert fsmb_stub.requested_paths == [_TOKEN_PATH, _REPORT_PATH, _TOKEN_PATH, _REPORT_PATH]


async def test_get_bearer_token_returns_the_current_token_when_the_rejected_one_was_already_replaced():
    """Two calls at once can both be answered 401 for the same token. The second to ask for a replacement gets the one the first fetched, so FSMB is asked for a token once."""
    fsmb_stub = _FsmbStub(_build_token_response('fresh'), accepted_bearer_tokens={'fresh'})
    client = _create_client_answered_by(fsmb_stub)
    current = await client._get_bearer_token()

    assert await client._get_bearer_token(rejected='revoked') == current
    assert fsmb_stub.requested_paths == [_TOKEN_PATH]


async def test_a_slash_in_the_customer_key_is_percent_encoded_in_the_request_path():
    fsmb_stub = _FsmbStub(_build_token_response('first'), accepted_bearer_tokens={'first'})

    await _create_client_answered_by(fsmb_stub, customer_key='a/b').get_current_report(_ALERTED_FID)

    expected = f'/v1/rosters/a%2Fb/members/{_ALERTED_FID}/reports/current/data'
    assert fsmb_stub.requests[-1].url.raw_path == expected.encode()


async def test_a_report_time_sent_without_a_time_zone_is_read_as_utc():
    body = {**_CLEARED_REPORT_BODY, 'asOfDateTimeUtc': '2023-01-18T19:13:07'}
    fsmb_stub = _FsmbStub(
        _build_token_response('first'), accepted_bearer_tokens={'first'}, answer_body=body
    )

    report = await _create_client_answered_by(fsmb_stub).get_current_report(_ALERTED_FID)

    assert isinstance(report, FsmbReport)
    assert report.as_of_date_time_utc == datetime(2023, 1, 18, 19, 13, 7, tzinfo=UTC)


async def test_a_report_with_null_for_a_field_that_may_only_be_left_out_raises_fsmb_error():
    """FSMB's API document lets ``medicalEducation`` be absent but not null."""
    body = {**_CLEARED_REPORT_BODY, 'medicalEducation': None}
    fsmb_stub = _FsmbStub(
        _build_token_response('first'), accepted_bearer_tokens={'first'}, answer_body=body
    )

    with pytest.raises(FsmbError) as raised:
        await _create_client_answered_by(fsmb_stub).get_current_report(_ALERTED_FID)

    assert str(raised.value) == (
        'FSMB sent a FsmbReport the client rejects: medicalEducation (value_error).'
    )


async def test_a_connection_failure_raises_fsmb_error():
    with pytest.raises(FsmbError) as raised:
        await _create_client_answered_by(_refuse_connection).get_current_report(_ALERTED_FID)

    # 'grant' is the request for a bearer token, the first request the client makes.
    assert str(raised.value) == 'FSMB grant call failed: ConnectError.'


async def test_a_connection_failure_is_logged_as_failed_with_the_kind_of_error(caplog):
    with pytest.raises(FsmbError):
        await _create_client_answered_by(_refuse_connection).get_current_report(_ALERTED_FID)

    (log,) = caplog.records
    assert (log.__dict__['operation'], log.__dict__['outcome'], log.__dict__['error']) == (
        'grant',
        'failed',
        'ConnectError',
    )


async def test_a_rejected_report_raises_and_logs_each_field_and_reason_but_no_values(caplog):
    legal = {
        'lastName': _ALERTED_LAST_NAME,
        'reportDate': '2022-07-25T00:00:00',
        'ssn': '123-45-6789',
    }
    body = {**_CLEARED_REPORT_BODY, 'names': {'legal': legal}, 'reportId': 'not-a-number'}
    fsmb_stub = _FsmbStub(
        _build_token_response('first'), accepted_bearer_tokens={'first'}, answer_body=body
    )

    with pytest.raises(FsmbError) as raised:
        await _create_client_answered_by(fsmb_stub).get_current_report(_ALERTED_FID)

    rejected = ['reportId (int_parsing)', 'names.legal.ssn (extra_forbidden)']
    assert str(raised.value) == f'FSMB sent a FsmbReport the client rejects: {", ".join(rejected)}.'
    # The validation error that caused this one holds the report's values, so it must not be attached.
    assert raised.value.__cause__ is None and raised.value.__suppress_context__
    (log,) = [r for r in caplog.records if r.getMessage() == 'FSMB body rejected']
    assert (log.__dict__['model'], log.__dict__['rejected_fields']) == ('FsmbReport', rejected)
    logged = render_messages_and_extra_fields(caplog.records)
    assert '123-45-6789' not in logged
    assert _ALERTED_LAST_NAME not in logged


async def test_a_token_response_without_an_access_token_raises_fsmb_error():
    def _answer_token_request_without_an_access_token(request: httpx.Request) -> httpx.Response:
        body = {'expires_in': 3600, 'token_type': 'Bearer', 'scope': 'pdc.member_read'}
        return httpx.Response(200, json=body)

    with pytest.raises(FsmbError) as raised:
        await _create_client_answered_by(
            _answer_token_request_without_an_access_token
        ).get_current_report(_ALERTED_FID)

    # _Grant is the client's model of a token response.
    assert str(raised.value) == 'FSMB sent a _Grant the client rejects: access_token (missing).'


# Search: against the local FSMB mock for FSMB's answers, and the stub for what the mock does not do.


async def test_a_search_by_name_and_birth_date_returns_the_fid_of_the_one_match(fsmb_mock_client):
    results = await fsmb_mock_client.search_physicians(
        name='Alexa Wood Checkey', birth_date=date(1988, 9, 2)
    )

    assert get_fid_of_single_match(results) == _FID_FOUND_BY_NAME_AND_BIRTH_DATE


async def test_a_search_by_name_and_license_number_returns_the_fid_of_the_one_match(
    fsmb_mock_client,
):
    results = await fsmb_mock_client.search_physicians(
        name='Philip James Testman', license_number='TEST2222'
    )

    assert get_fid_of_single_match(results) == _ALERTED_FID


async def test_get_fid_of_single_match_returns_none_when_a_search_has_several_matches(
    fsmb_mock_client,
):
    results = await fsmb_mock_client.search_physicians(name='Pat Common', npi='1234567890')

    assert [r.fid for r in results.items] == ['999999923', '999999931']
    assert get_fid_of_single_match(results) is None


async def test_get_fid_of_single_match_returns_none_when_a_search_has_no_match(fsmb_mock_client):
    results = await fsmb_mock_client.search_physicians(
        name='Robert Finaling', birth_date=date(1944, 1, 6)
    )

    assert (results.metadata.total_items, results.items) == (0, [])
    assert get_fid_of_single_match(results) is None


def test_get_fid_of_single_match_returns_none_when_the_page_shows_one_of_two_matches():
    results = FsmbPhysicianSearchResults.model_validate(
        {
            'metadata': {'page': 1, 'pageSize': 1, 'totalItems': 2},
            'items': [{'fid': _FID_FOUND_BY_NAME_AND_BIRTH_DATE, 'name': 'Alexa Wood Checkey'}],
        }
    )

    assert get_fid_of_single_match(results) is None


def test_get_fid_of_single_match_returns_none_when_fsmb_counts_one_match_but_lists_none():
    results = FsmbPhysicianSearchResults.model_validate(
        {'metadata': {'page': 1, 'pageSize': 25, 'totalItems': 1}, 'items': []}
    )

    assert get_fid_of_single_match(results) is None


_NO_MATCH_SEARCH_BODY: dict[str, object] = {
    'metadata': {'page': 1, 'pageSize': 25, 'totalItems': 0},
    'items': [],
}


def _create_client_whose_searches_get(
    search_response: httpx.Response,
) -> tuple[FsmbClient, list[httpx.Request]]:
    """Build an FSMB client whose token requests succeed and whose every other request gets ``search_response``.

    Also returns the list that each request the client sends is added to.
    """
    requests: list[httpx.Request] = []

    def _record_request_and_answer(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return (
            _build_token_response('first') if request.url.path == _TOKEN_PATH else search_response
        )

    return _create_client_answered_by(_record_request_and_answer), requests


async def test_a_search_posts_only_the_criteria_given_and_the_pa_practitioner_type():
    client, requests = _create_client_whose_searches_get(
        httpx.Response(200, json=_NO_MATCH_SEARCH_BODY)
    )

    await client.search_physicians(
        name='Alexa Wood Checkey', birth_date=date(1988, 9, 2), graduation_year='2014'
    )

    search = requests[-1]
    assert (search.method, search.url.path) == ('POST', _SEARCH_PATH)
    assert json.loads(search.content) == {
        'name': 'Alexa Wood Checkey',
        'birthDate': '1988-09-02',
        'graduationYear': '2014',
        'practitionerType': 'PA',
    }


async def test_a_search_without_birth_date_npi_or_license_number_raises_value_error_without_calling_fsmb():
    client, requests = _create_client_whose_searches_get(
        httpx.Response(200, json=_NO_MATCH_SEARCH_BODY)
    )

    with pytest.raises(ValueError) as raised:
        await client.search_physicians(name='Alexa Wood Checkey', medical_school='Somewhere')

    assert str(raised.value) == 'A search needs a birth date, an NPI, or a license number.'
    assert requests == []


async def test_a_search_with_values_fsmb_would_refuse_raises_value_error_naming_the_fields_only():
    client, requests = _create_client_whose_searches_get(
        httpx.Response(200, json=_NO_MATCH_SEARCH_BODY)
    )

    with pytest.raises(ValueError) as raised:
        await client.search_physicians(name='Al', npi='98765')

    assert str(raised.value) == (
        'FSMB would refuse this search: name (string_too_short), npi (string_pattern_mismatch).'
    )
    # The validation error that caused this one holds the values, so it must not be attached.
    assert raised.value.__cause__ is None
    assert requests == []


async def test_a_search_answered_401_is_retried_once_with_a_new_bearer_token():
    fsmb_stub = _FsmbStub(
        _build_token_response('first'),
        _build_token_response('second'),
        accepted_bearer_tokens={'second'},
        answer_body=_NO_MATCH_SEARCH_BODY,
    )

    results = await _create_client_answered_by(fsmb_stub).search_physicians(
        name='Robert Finaling', npi='1234567890'
    )

    assert results == FsmbPhysicianSearchResults.model_validate(_NO_MATCH_SEARCH_BODY)
    assert fsmb_stub.requested_paths == [_TOKEN_PATH, _SEARCH_PATH, _TOKEN_PATH, _SEARCH_PATH]


async def test_a_search_fsmb_answers_400_raises_fsmb_error():
    client, _ = _create_client_whose_searches_get(
        httpx.Response(400, json={'title': 'Bad Request'})
    )

    with pytest.raises(FsmbError) as raised:
        await client.search_physicians(name='Robert Finaling', npi='1234567890')

    assert str(raised.value) == 'FSMB answered 400 to a search.'


async def test_a_search_result_whose_name_is_an_object_raises_fsmb_error():
    # FSMB's API document defines a result's name as an object, but its written examples, which
    # the client follows, show a string. engineering/docs/fsmb.md says what to do if FSMB sends
    # the object.
    item = {'fid': _FID_FOUND_BY_NAME_AND_BIRTH_DATE, 'name': {'fullName': 'Alexa Wood Checkey'}}
    body = {'metadata': {'page': 1, 'pageSize': 25, 'totalItems': 1}, 'items': [item]}
    client, _ = _create_client_whose_searches_get(httpx.Response(200, json=body))

    with pytest.raises(FsmbError) as raised:
        await client.search_physicians(name='Alexa Wood Checkey', birth_date=date(1988, 9, 2))

    assert str(raised.value) == (
        'FSMB sent a FsmbPhysicianSearchResults the client rejects: items.0.name (string_type).'
    )


async def test_a_search_is_logged_with_its_status_and_outcome_but_not_the_name_birth_date_or_fid(
    fsmb_mock_client, caplog
):
    caplog.set_level(logging.INFO, logger='licensing_api.fsmb')

    await fsmb_mock_client.search_physicians(name='Alexa Wood Checkey', birth_date=date(1988, 9, 2))

    (log,) = [r for r in caplog.records if r.__dict__.get('operation') == 'search']
    assert (log.__dict__['status_code'], log.__dict__['outcome']) == (200, 'ok')
    logged = render_messages_and_extra_fields(caplog.records)
    assert 'Checkey' not in logged
    assert '1988' not in logged
    assert _FID_FOUND_BY_NAME_AND_BIRTH_DATE not in logged
