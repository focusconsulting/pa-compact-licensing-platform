"""The FSMB client: against fsmb-mock for FSMB's answers, and a stub transport for the bearer's lifecycle."""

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
    single_match,
)
from tests.conftest import TEST_SETTINGS

_ALERTED = '999999915'
_NOT_READY = '999999931'
_UNAVAILABLE = '999999949'
_NOT_ON_ROSTER = '123456789'


@pytest.fixture
async def fsmb() -> AsyncGenerator[FsmbClient]:
    client = create_fsmb_client(TEST_SETTINGS)
    yield client
    await client.aclose()


async def test_a_member_on_the_roster_gets_their_current_report(fsmb):
    report = await fsmb.get_current_report(_ALERTED)

    assert isinstance(report, FsmbReport)
    assert (report.fid, report.board_action_status) == (_ALERTED, BoardActionStatus.ALERTED)


async def test_a_member_without_a_report_yet_is_not_ready(fsmb):
    assert await fsmb.get_current_report(_NOT_READY) is REPORT_NOT_READY


async def test_an_fid_not_on_the_roster_is_none(fsmb):
    assert await fsmb.get_current_report(_NOT_ON_ROSTER) is None


@pytest.mark.parametrize('fid', ['12345678', '1234567890', 'abcdefghi', '12345678 '])
async def test_an_fid_that_is_not_nine_digits_is_refused_before_calling(fid):
    def fail(request: httpx.Request) -> httpx.Response:
        raise AssertionError('FSMB was called')

    with pytest.raises(ValueError, match='nine digits'):
        await _stubbed(fail).get_current_report(fid)


async def test_an_fsmb_error_raises(fsmb):
    with pytest.raises(FsmbError, match='503'):
        await fsmb.get_current_report(_UNAVAILABLE)


async def test_refused_credentials_raise():
    settings = Settings(fsmb_api_url=TEST_SETTINGS.fsmb_api_url, fsmb_client_id='someone-else')
    client = create_fsmb_client(settings)
    try:
        with pytest.raises(FsmbError, match='refused the client credentials'):
            await client.get_current_report(_ALERTED)
    finally:
        await client.aclose()


async def test_calls_are_logged_without_the_physician(fsmb, caplog):
    caplog.set_level(logging.INFO, logger='licensing_api.fsmb')

    await fsmb.get_current_report(_ALERTED)
    await fsmb.get_current_report(_NOT_READY)
    await fsmb.get_current_report(_NOT_ON_ROSTER)

    calls = [(r.__dict__['operation'], r.__dict__['outcome']) for r in caplog.records]
    assert calls == [
        ('grant', 'ok'),
        ('get_current_report', 'ok'),
        ('get_current_report', 'not_ready'),
        ('get_current_report', 'missing'),
    ]
    assert all(isinstance(r.__dict__['duration_ms'], int) for r in caplog.records)
    assert _ALERTED not in caplog.text and 'Testermancho' not in caplog.text


# Stub transport: the bearer's lifecycle and malformed bodies, which fsmb-mock does not produce.

_REPORT = {
    'fid': _ALERTED,
    'reportId': 1,
    'asOfDateTimeUtc': '2023-01-18T19:13:07',
    'boardActionStatus': 'Cleared',
    'names': {'legal': {'lastName': 'Testermancho', 'reportDate': '2022-07-25T00:00:00'}},
}


def _grant(bearer: str, expires_in: int = 3600) -> httpx.Response:
    body = {'expires_in': expires_in, 'token_type': 'Bearer', 'scope': 'pdc.member_read'}
    return httpx.Response(200, json={'access_token': bearer, **body})


class _Fsmb:
    """Issues bearers in turn, accepts only those in ``accepted``, and answers with ``report``."""

    def __init__(
        self, *grants: httpx.Response, accepted: set[str], report: dict | None = None
    ) -> None:
        self.grants = list(grants)
        self.accepted = accepted
        self.report = report or _REPORT
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path == '/connect/token':
            return self.grants.pop(0)
        if request.headers['Authorization'].removeprefix('Bearer ') in self.accepted:
            return httpx.Response(200, json=self.report)
        return httpx.Response(401)

    @property
    def grant_requests(self) -> list[httpx.Request]:
        return [r for r in self.requests if r.url.path == '/connect/token']


def _stubbed(
    handler: Callable[[httpx.Request], httpx.Response], customer_key: str = 'me'
) -> FsmbClient:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url='https://fsmb.test')
    return FsmbClient(http, client_id='id', client_secret='secret', customer_key=customer_key)


async def test_the_grant_sends_the_client_credentials_for_the_member_and_search_scopes():
    fsmb = _Fsmb(_grant('first'), accepted={'first'})

    await _stubbed(fsmb).get_current_report(_ALERTED)

    form = dict(httpx.QueryParams(fsmb.grant_requests[0].content.decode()))
    assert form == {
        'grant_type': 'client_credentials',
        'client_id': 'id',
        'client_secret': 'secret',
        'scope': 'pdc.member_read pdc.search',
    }
    assert 'Authorization' not in fsmb.grant_requests[0].headers


async def test_one_bearer_serves_calls_until_it_nears_expiry():
    fsmb = _Fsmb(_grant('first'), accepted={'first'})
    client = _stubbed(fsmb)

    await client.get_current_report(_ALERTED)
    await client.get_current_report(_ALERTED)

    assert len(fsmb.grant_requests) == 1


async def test_a_bearer_within_a_minute_of_expiry_is_replaced():
    fsmb = _Fsmb(_grant('first', expires_in=60), _grant('second'), accepted={'first', 'second'})
    client = _stubbed(fsmb)

    await client.get_current_report(_ALERTED)
    await client.get_current_report(_ALERTED)

    assert len(fsmb.grant_requests) == 2
    assert fsmb.requests[-1].headers['Authorization'] == 'Bearer second'


async def test_a_rejected_bearer_is_replaced_and_the_call_retried_once():
    fsmb = _Fsmb(_grant('revoked'), _grant('fresh'), accepted={'fresh'})

    report = await _stubbed(fsmb).get_current_report(_ALERTED)

    assert isinstance(report, FsmbReport)
    report_path = f'/v1/rosters/me/members/{_ALERTED}/reports/current/data'
    assert [r.url.path for r in fsmb.requests] == [
        '/connect/token',
        report_path,
        '/connect/token',
        report_path,
    ]


async def test_a_second_rejection_raises():
    fsmb = _Fsmb(_grant('revoked'), _grant('also-revoked'), accepted=set())

    with pytest.raises(FsmbError, match='401'):
        await _stubbed(fsmb).get_current_report(_ALERTED)


async def test_a_caller_whose_bearer_was_rejected_reuses_one_already_replaced():
    fsmb = _Fsmb(_grant('fresh'), accepted={'fresh'})
    client = _stubbed(fsmb)
    first = await client._current_bearer()

    assert await client._current_bearer(rejected='revoked') == first
    assert len(fsmb.grant_requests) == 1


async def test_the_customer_key_is_a_single_path_segment():
    fsmb = _Fsmb(_grant('first'), accepted={'first'})

    await _stubbed(fsmb, customer_key='a/b').get_current_report(_ALERTED)

    expected = f'/v1/rosters/a%2Fb/members/{_ALERTED}/reports/current/data'
    assert fsmb.requests[-1].url.raw_path == expected.encode()


async def test_a_report_time_without_a_zone_is_utc():
    fsmb = _Fsmb(_grant('first'), accepted={'first'})

    report = await _stubbed(fsmb).get_current_report(_ALERTED)

    assert isinstance(report, FsmbReport)
    assert report.as_of_date_time_utc == datetime(2023, 1, 18, 19, 13, 7, tzinfo=UTC)


async def test_null_where_the_document_allows_only_absence_is_rejected():
    fsmb = _Fsmb(_grant('first'), accepted={'first'}, report={**_REPORT, 'medicalEducation': None})

    with pytest.raises(FsmbError, match=r'rejects: medicalEducation \(value_error\)\.'):
        await _stubbed(fsmb).get_current_report(_ALERTED)


async def test_a_connection_failure_raises_and_is_logged(caplog):
    def unreachable(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError('refused', request=request)

    with pytest.raises(FsmbError, match='ConnectError'):
        await _stubbed(unreachable).get_current_report(_ALERTED)

    assert caplog.records[-1].__dict__['outcome'] == 'failed'


async def test_a_rejected_report_names_each_field_and_why_but_no_values(caplog):
    legal = {'lastName': 'Testermancho', 'reportDate': '2022-07-25T00:00:00', 'ssn': '123-45-6789'}
    report = {**_REPORT, 'names': {'legal': legal}, 'reportId': 'not-a-number'}
    fsmb = _Fsmb(_grant('first'), accepted={'first'}, report=report)

    with pytest.raises(FsmbError) as raised:
        await _stubbed(fsmb).get_current_report(_ALERTED)

    rejected = ['reportId (int_parsing)', 'names.legal.ssn (extra_forbidden)']
    assert str(raised.value) == f'FSMB sent a FsmbReport the client rejects: {", ".join(rejected)}.'
    assert raised.value.__cause__ is None and raised.value.__suppress_context__
    (log,) = [r for r in caplog.records if r.getMessage() == 'FSMB body rejected']
    assert (log.__dict__['model'], log.__dict__['rejected_fields']) == ('FsmbReport', rejected)
    assert '123-45-6789' not in caplog.text and 'Testermancho' not in caplog.text


async def test_a_malformed_grant_raises():
    def no_bearer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={'expires_in': 3600})

    with pytest.raises(FsmbError, match='_Grant the client rejects: access_token'):
        await _stubbed(no_bearer).get_current_report(_ALERTED)


# Search: against fsmb-mock for FSMB's answers, and a stub transport for what the mock doesn't produce.


async def test_a_search_by_name_and_birth_date_finds_the_one_pa(fsmb):
    results = await fsmb.search(name='Alexa Wood Checkey', birth_date=date(1988, 9, 2))

    assert single_match(results) == '999999907'


async def test_a_search_by_name_and_license_number_finds_the_one_pa(fsmb):
    results = await fsmb.search(name='Philip James Testman', license_number='TEST2222')

    assert single_match(results) == _ALERTED


async def test_several_matches_give_no_fid(fsmb):
    results = await fsmb.search(name='Pat Common', npi='1234567890')

    assert [r.fid for r in results.items] == ['999999923', '999999931']
    assert single_match(results) is None


async def test_no_match_gives_no_fid(fsmb):
    results = await fsmb.search(name='Robert Finaling', birth_date=date(1944, 1, 6))

    assert (results.metadata.total_items, results.items) == (0, [])
    assert single_match(results) is None


def test_one_result_on_a_page_of_several_matches_gives_no_fid():
    results = FsmbPhysicianSearchResults.model_validate(
        {
            'metadata': {'page': 1, 'pageSize': 1, 'totalItems': 2},
            'items': [{'fid': '999999907', 'name': 'Alexa Wood Checkey'}],
        }
    )

    assert single_match(results) is None


def _searched(answer: httpx.Response) -> tuple[FsmbClient, list[httpx.Request]]:
    requests: list[httpx.Request] = []

    def fsmb(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return _grant('first') if request.url.path == '/connect/token' else answer

    return _stubbed(fsmb), requests


_NO_MATCH = {'metadata': {'page': 1, 'pageSize': 25, 'totalItems': 0}, 'items': []}


async def test_a_search_sends_only_what_it_was_given_as_a_pa_search():
    client, requests = _searched(httpx.Response(200, json=_NO_MATCH))

    await client.search(
        name='Alexa Wood Checkey', birth_date=date(1988, 9, 2), graduation_year='2014'
    )

    search = requests[-1]
    assert (search.method, search.url.path) == ('POST', '/v2/rosters/me/search')
    assert json.loads(search.content) == {
        'name': 'Alexa Wood Checkey',
        'birthDate': '1988-09-02',
        'graduationYear': '2014',
        'practitionerType': 'PA',
    }


async def test_a_search_without_birth_date_npi_or_license_number_is_refused_before_calling():
    client, requests = _searched(httpx.Response(200, json=_NO_MATCH))

    with pytest.raises(ValueError, match='birth date, an NPI, or a license number'):
        await client.search(name='Alexa Wood Checkey', medical_school='Somewhere')

    assert requests == []


async def test_a_search_fsmb_would_refuse_is_refused_before_calling_without_its_values():
    client, requests = _searched(httpx.Response(200, json=_NO_MATCH))

    with pytest.raises(ValueError) as raised:
        await client.search(name='Al', npi='98765')

    assert str(raised.value) == (
        'FSMB would refuse this search: name (string_too_short), npi (string_pattern_mismatch).'
    )
    assert '98765' not in str(raised.value) and raised.value.__cause__ is None
    assert requests == []


async def test_a_search_with_a_rejected_bearer_is_retried_once():
    fsmb = _Fsmb(_grant('first'), _grant('second'), accepted={'second'}, report=_NO_MATCH)

    results = await _stubbed(fsmb).search(name='Robert Finaling', npi='1234567890')

    assert results.items == []
    assert len(fsmb.grant_requests) == 2


async def test_a_refused_search_raises():
    client, _ = _searched(httpx.Response(400, json={'title': 'Bad Request'}))

    with pytest.raises(FsmbError, match='400 to a search'):
        await client.search(name='Robert Finaling', npi='1234567890')


async def test_a_result_named_as_an_object_is_rejected():
    # FSMB's definition, unlike its examples; docs/fsmb.md says what to do if FSMB sends it.
    item = {'fid': '999999907', 'name': {'fullName': 'Alexa Wood Checkey'}}
    body = {**_NO_MATCH, 'metadata': {**_NO_MATCH['metadata'], 'totalItems': 1}, 'items': [item]}
    client, _ = _searched(httpx.Response(200, json=body))

    with pytest.raises(FsmbError, match=r'items\.0\.name \(string_type\)'):
        await client.search(name='Alexa Wood Checkey', birth_date=date(1988, 9, 2))


async def test_a_search_is_logged_without_who_was_searched_for(fsmb, caplog):
    caplog.set_level(logging.INFO, logger='licensing_api.fsmb')

    await fsmb.search(name='Alexa Wood Checkey', birth_date=date(1988, 9, 2))

    (log,) = [r for r in caplog.records if r.__dict__.get('operation') == 'search']
    assert (log.__dict__['status_code'], log.__dict__['outcome']) == (200, 'ok')
    assert (
        'Checkey' not in caplog.text
        and '1988' not in caplog.text
        and '999999907' not in caplog.text
    )
