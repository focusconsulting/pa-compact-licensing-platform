"""The Worker's lookups of a PA's NCCPA certification and FSMB licenses, against the local NCCPA and FSMB mocks."""

from collections.abc import AsyncGenerator, Callable
from datetime import UTC, date, datetime
from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.context import get_system_context
from licensing_api.credential_checks import build_credential_check_handlers
from licensing_api.events import Handler
from licensing_api.fsmb import create_fsmb_client
from licensing_api.nccpa import TOKEN_PATH, NccpaClient, create_nccpa_client
from licensing_api.repo.audit_log import AuditLogEntry
from licensing_api.repo.credential_lookup import CredentialLookup
from licensing_api.repo.domain_event import DomainEvent, EventType
from licensing_api.repo.participation_application import ApplicationStatus, ParticipationApplication
from licensing_api.repo.practitioner import Practitioner
from tests.conftest import TEST_SETTINGS
from tests.event_helpers import emit_event_and_run_handler
from tests.factories import assert_database_rejects, make_application, make_practitioner

# PA IDs the local NCCPA mock (engineering/mocks/nccpa) answers for, each named for its answer.
_CERTIFIED_PA_ID = '1234560'
_LAPSED_PA_ID = '1234569'
_UNKNOWN_PA_ID = '1234567'
_NCCPA_IN_MAINTENANCE_PA_ID = '1000033'

_RECEIVED_AT = datetime(2026, 10, 14, 17, tzinfo=UTC)
_LAPSED_PA_ANSWER = {
    'paId': 1234569,
    'firstName': 'Logan',
    'lastName': 'Lapsed',
    'certificationStatus': 'Not Certified',
    'certificationDate': '2008-06-01T00:00:00',
    'expirationDate': '2024-12-31T00:00:00',
}
_CERTIFIED_PA_ANSWER = {
    'paId': 1234560,
    'firstName': 'Casey',
    'lastName': 'Certified',
    'certificationStatus': 'Certified',
    'certificationDate': '2010-06-01T00:00:00',
    'expirationDate': '2028-12-31T00:00:00',
}


@pytest.fixture
async def credential_check_handlers_by_name() -> AsyncGenerator[dict[str, Handler]]:
    """Yield the two credential check handlers by name, calling the local NCCPA and FSMB mocks, and close their clients after the test."""
    nccpa = create_nccpa_client(TEST_SETTINGS)
    fsmb = create_fsmb_client(TEST_SETTINGS)
    yield {handler.name: handler for handler in build_credential_check_handlers(nccpa, fsmb)}
    await nccpa.aclose()
    await fsmb.aclose()


@pytest.fixture
def look_up_nccpa_certification(credential_check_handlers_by_name) -> Handler:
    """Return the handler that asks NCCPA for a PA's certification."""
    return credential_check_handlers_by_name['credential_checks.look_up_nccpa_certification']


@pytest.fixture
def look_up_fsmb_licenses(credential_check_handlers_by_name) -> Handler:
    """Return the handler that asks FSMB for a PA's licenses."""
    return credential_check_handlers_by_name['credential_checks.look_up_fsmb_licenses']


async def _make_kansas_application_for_pa_with_certification_number(
    session: AsyncSession, certification_number: str | None
) -> ParticipationApplication:
    """Insert a PA who gave ``certification_number`` as their NCCPA ID, or none, and the application they sent to Kansas at ``_RECEIVED_AT``."""
    practitioner = await make_practitioner(session, nccpa_certification_number=certification_number)
    return await make_application(
        session,
        practitioner,
        qualifying_license_state_code='KS',
        status=ApplicationStatus.SUBMITTED,
        opened_at=_RECEIVED_AT,
    )


async def _fetch_credential_lookups(session: AsyncSession) -> list[CredentialLookup]:
    """Return every stored lookup, oldest first."""
    statement = select(CredentialLookup).order_by(col(CredentialLookup.id))
    return list((await session.scalars(statement)).all())


def _pick_stored_answer(lookup: CredentialLookup) -> dict[str, Any]:
    """Return the fields of a stored lookup that hold what was asked and what was answered."""
    return lookup.model_dump(
        include={
            'practitioner_id',
            'application_id',
            'event_id',
            'provider',
            'outcome',
            'result',
            'raw_response',
        }
    )


def _build_expected_certified_pa_lookup(
    application: ParticipationApplication, event: DomainEvent
) -> dict[str, Any]:
    """Build what ``_pick_stored_answer`` returns for NCCPA's answer about ``_CERTIFIED_PA_ID``, asked for ``event``."""
    return {
        'practitioner_id': application.practitioner_id,
        'application_id': application.id,
        'event_id': event.event_id,
        'provider': 'nccpa',
        'outcome': 'found',
        'result': {
            'certification_status': 'Certified',
            'certification_date': '2010-06-01',
            'expiration_date': '2028-12-31',
            'first_name': 'Casey',
            'last_name': 'Certified',
        },
        'raw_response': _CERTIFIED_PA_ANSWER,
    }


def _build_expected_lookup_with_no_answer(
    application: ParticipationApplication, event: DomainEvent, provider: str, outcome: str
) -> dict[str, Any]:
    """Build what ``_pick_stored_answer`` returns for a lookup that ended in ``outcome`` with nothing to store from ``provider``."""
    return {
        'practitioner_id': application.practitioner_id,
        'application_id': application.id,
        'event_id': event.event_id,
        'provider': provider,
        'outcome': outcome,
        'result': {},
        'raw_response': None,
    }


async def test_a_certified_pas_lookup_stores_the_status_dates_and_name_and_the_whole_answer_from_nccpa(
    db_session, look_up_nccpa_certification
):
    application = await _make_kansas_application_for_pa_with_certification_number(
        db_session, _CERTIFIED_PA_ID
    )

    event = await emit_event_and_run_handler(
        db_session, look_up_nccpa_certification, EventType.APPLICATION_SUBMITTED, application
    )

    lookups = await _fetch_credential_lookups(db_session)
    assert [_pick_stored_answer(lookup) for lookup in lookups] == [
        _build_expected_certified_pa_lookup(application, event)
    ]


async def test_a_resubmitted_application_is_looked_up_again(
    db_session, look_up_nccpa_certification
):
    application = await _make_kansas_application_for_pa_with_certification_number(
        db_session, _CERTIFIED_PA_ID
    )
    submitted = await emit_event_and_run_handler(
        db_session, look_up_nccpa_certification, EventType.APPLICATION_SUBMITTED, application
    )

    resubmitted = await emit_event_and_run_handler(
        db_session, look_up_nccpa_certification, EventType.APPLICATION_RESUBMITTED, application
    )

    lookups = await _fetch_credential_lookups(db_session)
    assert [_pick_stored_answer(lookup) for lookup in lookups] == [
        _build_expected_certified_pa_lookup(application, submitted),
        _build_expected_certified_pa_lookup(application, resubmitted),
    ]


async def test_a_pa_whose_certification_lapsed_is_stored_as_found_and_not_certified(
    db_session, look_up_nccpa_certification
):
    application = await _make_kansas_application_for_pa_with_certification_number(
        db_session, _LAPSED_PA_ID
    )

    event = await emit_event_and_run_handler(
        db_session, look_up_nccpa_certification, EventType.APPLICATION_SUBMITTED, application
    )

    (lookup,) = await _fetch_credential_lookups(db_session)
    assert _pick_stored_answer(lookup) == {
        'practitioner_id': application.practitioner_id,
        'application_id': application.id,
        'event_id': event.event_id,
        'provider': 'nccpa',
        'outcome': 'found',
        'result': {
            'certification_status': 'Not Certified',
            'certification_date': '2008-06-01',
            'expiration_date': '2024-12-31',
            'first_name': 'Logan',
            'last_name': 'Lapsed',
        },
        'raw_response': _LAPSED_PA_ANSWER,
    }


@pytest.mark.parametrize(
    'certification_number',
    [
        pytest.param(_UNKNOWN_PA_ID, id='an_id_nccpa_does_not_know'),
        pytest.param('PA-C 1234560', id='text_that_is_not_an_nccpa_id'),
    ],
)
async def test_a_pa_nccpa_does_not_know_is_stored_as_no_match_with_no_answer(
    db_session, look_up_nccpa_certification, certification_number
):
    application = await _make_kansas_application_for_pa_with_certification_number(
        db_session, certification_number
    )

    event = await emit_event_and_run_handler(
        db_session, look_up_nccpa_certification, EventType.APPLICATION_SUBMITTED, application
    )

    (lookup,) = await _fetch_credential_lookups(db_session)
    assert _pick_stored_answer(lookup) == _build_expected_lookup_with_no_answer(
        application, event, 'nccpa', 'no_match'
    )


async def test_a_pa_who_gave_no_certification_number_is_not_looked_up(
    db_session, look_up_nccpa_certification
):
    application = await _make_kansas_application_for_pa_with_certification_number(db_session, None)

    await emit_event_and_run_handler(
        db_session, look_up_nccpa_certification, EventType.APPLICATION_SUBMITTED, application
    )

    assert await _fetch_credential_lookups(db_session) == []


async def test_an_error_from_nccpa_is_stored_as_failed_and_not_raised(
    db_session, look_up_nccpa_certification
):
    application = await _make_kansas_application_for_pa_with_certification_number(
        db_session, _NCCPA_IN_MAINTENANCE_PA_ID
    )

    event = await emit_event_and_run_handler(
        db_session, look_up_nccpa_certification, EventType.APPLICATION_SUBMITTED, application
    )

    (lookup,) = await _fetch_credential_lookups(db_session)
    assert _pick_stored_answer(lookup) == _build_expected_lookup_with_no_answer(
        application, event, 'nccpa', 'failed'
    )


@pytest.fixture
async def get_nccpa_lookup_answered_with() -> AsyncGenerator[Callable[[dict[str, Any]], Handler]]:
    """A function that returns the NCCPA lookup handler, with a stand-in for NCCPA that answers every certification request with the body given."""
    fsmb = create_fsmb_client(TEST_SETTINGS)

    def get_handler(answer: dict[str, Any]) -> Handler:
        def answer_request(request: httpx.Request) -> httpx.Response:
            if request.url.path == TOKEN_PATH:
                return httpx.Response(
                    200, json={'access_token': 'bearer', 'token_type': 'bearer', 'expires_in': 3599}
                )
            return httpx.Response(200, json=answer)

        http = httpx.AsyncClient(
            transport=httpx.MockTransport(answer_request), base_url='https://nccpa.test'
        )
        nccpa = NccpaClient(http, client_id='id', client_secret='secret')
        look_up_nccpa_certification, _ = build_credential_check_handlers(nccpa, fsmb)
        return look_up_nccpa_certification

    yield get_handler
    await fsmb.aclose()


async def test_an_answer_from_nccpa_with_no_certification_status_is_stored_as_failed(
    db_session, get_nccpa_lookup_answered_with
):
    """NCCPA's API document allows an answer of ``{}``. It says nothing about the PA, so it is not stored as found."""
    application = await _make_kansas_application_for_pa_with_certification_number(
        db_session, _CERTIFIED_PA_ID
    )
    look_up_nccpa_certification = get_nccpa_lookup_answered_with({})

    event = await emit_event_and_run_handler(
        db_session, look_up_nccpa_certification, EventType.APPLICATION_SUBMITTED, application
    )

    (lookup,) = await _fetch_credential_lookups(db_session)
    assert _pick_stored_answer(lookup) == _build_expected_lookup_with_no_answer(
        application, event, 'nccpa', 'failed'
    )


async def test_an_answer_from_nccpa_with_only_a_certification_status_is_stored_as_found(
    db_session, get_nccpa_lookup_answered_with
):
    application = await _make_kansas_application_for_pa_with_certification_number(
        db_session, _CERTIFIED_PA_ID
    )
    look_up_nccpa_certification = get_nccpa_lookup_answered_with(
        {'certificationStatus': 'Not Certified'}
    )

    event = await emit_event_and_run_handler(
        db_session, look_up_nccpa_certification, EventType.APPLICATION_SUBMITTED, application
    )

    (lookup,) = await _fetch_credential_lookups(db_session)
    assert _pick_stored_answer(lookup) == {
        'practitioner_id': application.practitioner_id,
        'application_id': application.id,
        'event_id': event.event_id,
        'provider': 'nccpa',
        'outcome': 'found',
        'result': {
            'certification_status': 'Not Certified',
            'certification_date': None,
            'expiration_date': None,
            'first_name': None,
            'last_name': None,
        },
        'raw_response': {
            'paId': None,
            'firstName': None,
            'lastName': None,
            'certificationStatus': 'Not Certified',
            'certificationDate': None,
            'expirationDate': None,
        },
    }


async def test_running_the_handler_twice_for_one_event_stores_one_lookup(
    db_session, look_up_nccpa_certification
):
    application = await _make_kansas_application_for_pa_with_certification_number(
        db_session, _CERTIFIED_PA_ID
    )
    event = await emit_event_and_run_handler(
        db_session, look_up_nccpa_certification, EventType.APPLICATION_SUBMITTED, application
    )

    await look_up_nccpa_certification.run(db_session, await get_system_context(db_session), event)

    assert len(await _fetch_credential_lookups(db_session)) == 1


async def test_a_lookup_writes_an_audit_entry_naming_the_provider(
    db_session, look_up_nccpa_certification
):
    application = await _make_kansas_application_for_pa_with_certification_number(
        db_session, _CERTIFIED_PA_ID
    )

    await emit_event_and_run_handler(
        db_session, look_up_nccpa_certification, EventType.APPLICATION_SUBMITTED, application
    )

    (lookup,) = await _fetch_credential_lookups(db_session)
    statement = select(AuditLogEntry).where(
        col(AuditLogEntry.action) == 'credential_lookup.performed'
    )
    entry = (await db_session.scalars(statement)).one()
    assert entry.model_dump(include={'entity_type', 'entity_id', 'after'}) == {
        'entity_type': 'credential_lookups',
        'entity_id': lookup.id,
        'after': {'provider': 'nccpa'},
    }


async def test_the_database_rejects_a_change_to_a_stored_lookup(
    db_session, look_up_nccpa_certification
):
    application = await _make_kansas_application_for_pa_with_certification_number(
        db_session, _CERTIFIED_PA_ID
    )
    await emit_event_and_run_handler(
        db_session, look_up_nccpa_certification, EventType.APPLICATION_SUBMITTED, application
    )

    await assert_database_rejects(db_session, "UPDATE credential_lookups SET outcome = 'failed'")


# What the local FSMB mock (engineering/mocks/fsmb) answers for. A search for Alexa Wood Checkey,
# born 1988-09-02, finds one person, whose report holds one Ohio license. A search for Pat
# Common finds two people. Each ID below is named for the mock's answer to a report request.
_PROFILE_FSMB_FINDS_ONCE = {
    'legal_first_name': 'Alexa',
    'legal_middle_name': 'Wood',
    'legal_last_name': 'Checkey',
    'date_of_birth': date(1988, 9, 2),
}
_FSMB_ID_OF_THE_PA_FOUND_ONCE = '999999907'
_FSMB_ID_WITH_A_BOARD_ORDER = '999999915'
_FSMB_ID_WHOSE_REPORT_IS_NOT_READY = '999999931'
_FSMB_ID_NOT_ON_THE_ROSTER = '123456789'
_FSMB_ID_FSMB_IS_UNAVAILABLE_FOR = '999999949'

# The whole report the local FSMB mock gives for Alexa Checkey
# (engineering/mocks/fsmb/mappings/report-999999907-cleared.json).
_ALEXA_CHECKEY_FSMB_REPORT = {
    'fid': '999999907',
    'reportId': 2447718,
    'asOfDateTimeUtc': '2023-01-18T19:23:07Z',
    'generatedByUser': 'apiuser',
    'boardActionStatus': 'Cleared',
    'boardOrders': [],
    'names': {
        'legal': {
            'firstName': 'Alexa',
            'middleName': 'Wood',
            'lastName': 'Checkey',
            'suffix': '',
            'reportDate': '2020-05-04T00:00:00',
        },
        'other': [],
    },
    'birthDate': {
        'month': '09',
        'day': '02',
        'year': '1988',
        'date': '1988-09-02T00:00:00',
        'reportDate': '2020-05-04T00:00:00',
    },
    'medicalEducation': {
        'school': {
            'name': 'Ohio University Heritage College of Osteopathic Medicine',
            'alternateNames': ['Ohio University College of Osteopathic Medicine'],
            'cibisCode': '039120',
            'schoolTypeCode': 'DO',
            'schoolTypeDescription': 'Doctor of Osteopathy',
            'city': 'Athens',
            'stateCode': 'OH',
            'stateDescription': 'Ohio',
            'countryCode': 'US',
            'countryDescription': 'UNITED STATES',
            'isVerified': True,
            'reportDate': '2020-05-04T00:00:00',
        },
        'graduationDate': {'year': '2014', 'isVerified': True, 'reportDate': '2020-05-04T00:00:00'},
        'degree': {
            'code': 'DO',
            'description': 'Doctor of Osteopathy',
            'isVerified': True,
            'reportDate': '2020-05-04T00:00:00',
        },
    },
    'licenses': [
        {
            'reportDate': '2020-05-04T00:00:00',
            'licenseType': 'Full',
            'issuerName': 'OH',
            'issuerDescription': 'State Medical Board of Ohio',
            'status': 'Active',
            'licenseNumber': 'TEST4444',
            'issueDate': '2017-07-01T00:00:00',
            'expirationDate': '2027-01-31T00:00:00',
        }
    ],
    'npi': [
        {'npiNumber': '1588667638', 'entityType': 'Individual', 'reportDate': '2020-05-04T00:00:00'}
    ],
    'abms': {'certifications': []},
    'aoa': {
        'certifications': [
            {
                'aoaId': '123456',
                'reportDate': '2022-02-28T00:00:00',
                'boardName': 'American Osteopathic Board of Family Physicians',
                'certificationName': 'Family Medicine/OMT',
                'certificationStatus': 'Active',
                'certificationType': 'Primary',
                'isOccParticipating': True,
                'isOccRequired': True,
                'certificationIssueDate': '2018-01-01T00:00:00',
                'certificationEndDate': None,
                'recertificationIssueDate': None,
                'recertificationExpireDate': '2026-12-31T00:00:00',
            }
        ]
    },
    'dea': {'certifications': []},
}


async def _make_ohio_application_for_pa_with_profile(
    session: AsyncSession, **profile: Any
) -> ParticipationApplication:
    """Insert a PA with the ``profile`` fields given, and the application they sent to Ohio at ``_RECEIVED_AT``."""
    practitioner = await make_practitioner(session, **profile)
    return await make_application(
        session,
        practitioner,
        qualifying_license_state_code='OH',
        status=ApplicationStatus.SUBMITTED,
        opened_at=_RECEIVED_AT,
    )


async def _fetch_saved_fsmb_id(
    session: AsyncSession, application: ParticipationApplication
) -> str | None:
    """Return the FSMB ID saved on the PA who sent ``application``, or None when none is saved."""
    return (await session.get_one(Practitioner, application.practitioner_id)).fsmb_fid


async def test_a_pa_fsmb_finds_once_has_their_licenses_and_the_whole_fsmb_report_stored(
    db_session, look_up_fsmb_licenses
):
    application = await _make_ohio_application_for_pa_with_profile(
        db_session, **_PROFILE_FSMB_FINDS_ONCE
    )

    event = await emit_event_and_run_handler(
        db_session, look_up_fsmb_licenses, EventType.APPLICATION_SUBMITTED, application
    )

    (lookup,) = await _fetch_credential_lookups(db_session)
    assert _pick_stored_answer(lookup) == {
        'practitioner_id': application.practitioner_id,
        'application_id': application.id,
        'event_id': event.event_id,
        'provider': 'fsmb',
        'outcome': 'found',
        'result': {
            'as_of': '2023-01-18T19:23:07+00:00',
            'licenses': [
                {
                    'issuer_name': 'OH',
                    'license_type': 'Full',
                    'status': 'Active',
                    'license_number': 'TEST4444',
                    'issue_date': '2017-07-01',
                    'expiration_date': '2027-01-31',
                    'report_date': '2020-05-04',
                }
            ],
        },
        'raw_response': _ALEXA_CHECKEY_FSMB_REPORT,
    }


async def test_the_id_fsmb_gives_a_pa_it_finds_once_is_saved_on_the_pa(
    db_session, look_up_fsmb_licenses
):
    application = await _make_ohio_application_for_pa_with_profile(
        db_session, **_PROFILE_FSMB_FINDS_ONCE
    )

    await emit_event_and_run_handler(
        db_session, look_up_fsmb_licenses, EventType.APPLICATION_SUBMITTED, application
    )

    assert await _fetch_saved_fsmb_id(db_session, application) == _FSMB_ID_OF_THE_PA_FOUND_ONCE


# Profiles a search of the local FSMB mock does not find exactly one person for, each with the
# outcome the lookup stores.
_PROFILES_FSMB_DOES_NOT_FIND_ONCE = [
    pytest.param(
        {'legal_first_name': 'Pat', 'legal_last_name': 'Assistant'},
        'no_match',
        id='a_name_fsmb_does_not_know',
    ),
    pytest.param(
        {'legal_first_name': 'Pat', 'legal_last_name': 'Common'},
        'several_matches',
        id='a_name_two_people_share',
    ),
    pytest.param(
        {**_PROFILE_FSMB_FINDS_ONCE, 'date_of_birth': None},
        'no_match',
        id='a_pa_with_no_date_of_birth_to_search_by',
    ),
]


@pytest.mark.parametrize(('profile', 'outcome'), _PROFILES_FSMB_DOES_NOT_FIND_ONCE)
async def test_a_pa_fsmb_does_not_find_exactly_once_is_stored_with_no_answer(
    db_session, look_up_fsmb_licenses, profile, outcome
):
    application = await _make_ohio_application_for_pa_with_profile(db_session, **profile)

    event = await emit_event_and_run_handler(
        db_session, look_up_fsmb_licenses, EventType.APPLICATION_SUBMITTED, application
    )

    (lookup,) = await _fetch_credential_lookups(db_session)
    assert _pick_stored_answer(lookup) == _build_expected_lookup_with_no_answer(
        application, event, 'fsmb', outcome
    )


@pytest.mark.parametrize(('profile', 'outcome'), _PROFILES_FSMB_DOES_NOT_FIND_ONCE)
async def test_no_fsmb_id_is_saved_on_a_pa_fsmb_does_not_find_exactly_once(
    db_session, look_up_fsmb_licenses, profile, outcome
):
    application = await _make_ohio_application_for_pa_with_profile(db_session, **profile)

    await emit_event_and_run_handler(
        db_session, look_up_fsmb_licenses, EventType.APPLICATION_SUBMITTED, application
    )

    assert await _fetch_saved_fsmb_id(db_session, application) is None


@pytest.mark.parametrize(
    ('saved_fsmb_id', 'outcome'),
    [
        pytest.param(_FSMB_ID_WHOSE_REPORT_IS_NOT_READY, 'no_report', id='report_not_ready'),
        pytest.param(_FSMB_ID_NOT_ON_THE_ROSTER, 'no_report', id='not_on_the_roster'),
        pytest.param(_FSMB_ID_FSMB_IS_UNAVAILABLE_FOR, 'failed', id='fsmb_unavailable'),
    ],
)
async def test_a_pa_fsmb_gives_no_report_for_is_stored_with_no_answer_and_nothing_is_raised(
    db_session, look_up_fsmb_licenses, saved_fsmb_id, outcome
):
    application = await _make_ohio_application_for_pa_with_profile(
        db_session, fsmb_fid=saved_fsmb_id
    )

    event = await emit_event_and_run_handler(
        db_session, look_up_fsmb_licenses, EventType.APPLICATION_SUBMITTED, application
    )

    (lookup,) = await _fetch_credential_lookups(db_session)
    assert _pick_stored_answer(lookup) == _build_expected_lookup_with_no_answer(
        application, event, 'fsmb', outcome
    )


def _build_stored_fsmb_license(
    issuer_name: str,
    license_type: str,
    status: str,
    license_number: str,
    issue_date: str,
    expiration_date: str,
) -> dict[str, str]:
    """Build one license as the lookup stores it from the mock's report for ``_FSMB_ID_WITH_A_BOARD_ORDER``, whose licenses were all reported on 2011-11-11."""
    return {
        'issuer_name': issuer_name,
        'license_type': license_type,
        'status': status,
        'license_number': license_number,
        'issue_date': issue_date,
        'expiration_date': expiration_date,
        'report_date': '2011-11-11',
    }


async def test_a_reports_board_orders_are_kept_in_the_whole_report_and_left_out_of_the_stored_result(
    db_session, look_up_fsmb_licenses
):
    application = await _make_ohio_application_for_pa_with_profile(
        db_session, fsmb_fid=_FSMB_ID_WITH_A_BOARD_ORDER
    )

    await emit_event_and_run_handler(
        db_session, look_up_fsmb_licenses, EventType.APPLICATION_SUBMITTED, application
    )

    (lookup,) = await _fetch_credential_lookups(db_session)
    assert lookup.raw_response is not None
    # The mock's report for this ID holds one board order, numbered 7001234.
    assert [order['orderId'] for order in lookup.raw_response['boardOrders']] == [7001234]
    assert lookup.result == {
        'as_of': '2023-01-18T19:13:07.030000+00:00',
        'licenses': [
            _build_stored_fsmb_license(
                'AL', 'Administrative', 'Active', 'TEST1111', '2010-07-01', '2030-06-30'
            ),
            _build_stored_fsmb_license(
                'AK', 'Teaching', 'Expired', 'TEST2222', '2001-07-01', '2012-06-30'
            ),
            _build_stored_fsmb_license(
                'AZ', 'Full', 'Active', 'TEST3333', '2010-07-01', '2030-06-30'
            ),
            _build_stored_fsmb_license(
                'NH', 'Full', 'Active', 'TEST555', '2004-07-01', '2030-06-30'
            ),
        ],
    }


async def test_running_the_fsmb_handler_twice_for_one_event_stores_one_lookup(
    db_session, look_up_fsmb_licenses
):
    application = await _make_ohio_application_for_pa_with_profile(
        db_session, **_PROFILE_FSMB_FINDS_ONCE
    )
    event = await emit_event_and_run_handler(
        db_session, look_up_fsmb_licenses, EventType.APPLICATION_SUBMITTED, application
    )

    await look_up_fsmb_licenses.run(db_session, await get_system_context(db_session), event)

    assert len(await _fetch_credential_lookups(db_session)) == 1
