"""Applying for privileges: the states a PA can choose, applying, and what the requests awaiting payment cost."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.repo.adverse_action import AdverseActionTarget
from licensing_api.repo.attestation import PrivilegeRequestAttestation
from licensing_api.repo.document import Document, DocumentOwnerType, ScanStatus
from licensing_api.repo.domain_event import DomainEvent, EventType
from licensing_api.repo.fee import Fee, FeeType
from licensing_api.repo.participation_application import ParticipationApplication
from licensing_api.repo.practitioner import Practitioner
from licensing_api.repo.privilege_request import PrivilegeRequest, PrivilegeRequestStatus
from licensing_api.repo.qualifying_license import QualifyingLicense
from licensing_api.repo.state import ProofRequirement, State
from licensing_api.repo.user import User
from tests.factories import (
    get_system_user_id,
    make_adverse_action,
    make_application,
    make_eligible_application,
    make_practitioner,
    make_privilege,
    make_submitted_request,
)

_OPTIONS_ENDPOINT = '/api/me/privilege-requests/options'
_APPLY_ENDPOINT = '/api/me/privilege-requests'
_AWAITING_PAYMENT_ENDPOINT = '/api/me/privilege-requests/awaiting-payment'

# Live members with a privilege fee: Oklahoma asks for the jurisprudence attestation, Missouri
# for an uploaded proof, and Colorado and Nebraska for neither.
_PRIVILEGE_FEES_CENTS = {'OK': 10_000, 'MO': 12_500, 'CO': 9_000, 'NE': 8_000}
_ADMINISTRATIVE_FEE_CENTS = 1_000
_GENERAL_ATTESTATIONS = [
    {'code': 'patient_location_compliance', 'version': 1},
    {'code': 'supervision_compliance', 'version': 1},
    {'code': 'prescribing_compliance', 'version': 1},
    {'code': 'adverse_action_self_report', 'version': 1},
]
_JURISPRUDENCE = {'code': 'jurisprudence', 'version': 1}


@dataclass(frozen=True)
class _Pa:
    """A PA whose Kansas license expires on 2027-12-31."""

    email: str
    practitioner: Practitioner


def _run_on_app_event_loop[T](
    client: TestClient, coroutine_function: Callable[[], Awaitable[T]]
) -> T:
    """Run ``coroutine_function`` on the event loop the app runs on, where ``route_db_session`` lives, and return its result."""
    assert client.portal is not None
    return client.portal.call(coroutine_function)


async def _set_up_member_states(session: AsyncSession) -> None:
    """Make Kansas and the states with a fee live, Iowa live with no fee, and Texas a member that is not live."""
    await session.execute(update(State).values(is_member=False, is_live=False))
    live = ['KS', 'IA', *_PRIVILEGE_FEES_CENTS]
    await session.execute(
        update(State)
        .where(col(State.code).in_(live))
        .values(is_member=True, is_live=True, can_be_sql=True)
    )
    await session.execute(update(State).where(col(State.code) == 'TX').values(is_member=True))
    await session.execute(
        update(State)
        .where(col(State.code) == 'OK')
        .values(
            jurisprudence_requirement=ProofRequirement.ATTESTATION,
            practice_requirements_url='https://ok.example/pa-practice',
        )
    )
    await session.execute(
        update(State)
        .where(col(State.code) == 'MO')
        .values(jurisprudence_requirement=ProofRequirement.PROOF_UPLOAD)
    )
    system_id = await get_system_user_id(session)
    for state_code, cents in [*_PRIVILEGE_FEES_CENTS.items(), (None, _ADMINISTRATIVE_FEE_CENTS)]:
        session.add(
            Fee(
                state_code=state_code,
                fee_type=FeeType.PRIVILEGE,
                amount_cents=cents,
                effective_from=date(2020, 1, 1),
                created_by=system_id,
            )
        )
    await session.flush()


async def _make_pa(session: AsyncSession) -> _Pa:
    practitioner = await make_practitioner(session)
    user = await session.get_one(User, practitioner.user_id)
    return _Pa(user.email, practitioner)


@pytest.fixture
def pa(client, route_db_session) -> _Pa:
    """Insert a PA with no application, and the member states and fees."""

    async def _make() -> _Pa:
        await _set_up_member_states(route_db_session)
        return await _make_pa(route_db_session)

    return _run_on_app_event_loop(client, _make)


@pytest.fixture
def eligible_pa(client, route_db_session, pa) -> _Pa:
    """``pa``, whose Kansas application was found eligible."""

    async def _make() -> None:
        await make_eligible_application(route_db_session, pa.practitioner)

    _run_on_app_event_loop(client, _make)
    return pa


def _get_eligible_application(
    client: TestClient, session: AsyncSession, pa: _Pa
) -> ParticipationApplication:
    async def _read() -> ParticipationApplication:
        return (
            await session.scalars(
                select(ParticipationApplication).where(
                    col(ParticipationApplication.practitioner_id) == pa.practitioner.id
                )
            )
        ).one()

    return _run_on_app_event_loop(client, _read)


def _insert_upload(client: TestClient, session: AsyncSession, pa: _Pa, **overrides: object) -> str:
    """Insert a clean PDF the PA uploaded and has not attached yet, and return its public ID."""

    async def _insert() -> str:
        public_id = uuid4()
        session.add(
            Document(
                **{
                    'public_id': public_id,
                    'kind': 'jurisprudence_proof',
                    'file_name': 'jurisprudence.pdf',
                    'content_type': 'application/pdf',
                    'size_bytes': 1000,
                    'storage_key': f'documents/{public_id}',
                    'scan_status': ScanStatus.CLEAN,
                    'created_by': pa.practitioner.user_id,
                    **overrides,
                }
            )
        )
        await session.flush()
        return str(public_id)

    return _run_on_app_event_loop(client, _insert)


def _apply(client, pa_auth_header, pa: _Pa, **overrides: object):
    body = {
        'remote_state_codes': ['CO'],
        'attestations': _GENERAL_ATTESTATIONS,
        'sworn': True,
        'sworn_name': 'Pat Assistant',
        'proof_document_ids': {},
        **overrides,
    }
    return client.post(_APPLY_ENDPOINT, json=body, headers=pa_auth_header(pa.email))


def _read_requests(client: TestClient, session: AsyncSession, pa: _Pa) -> list[PrivilegeRequest]:
    async def _read() -> list[PrivilegeRequest]:
        return list(
            (
                await session.scalars(
                    select(PrivilegeRequest)
                    .where(col(PrivilegeRequest.practitioner_id) == pa.practitioner.id)
                    .order_by(col(PrivilegeRequest.remote_state_code))
                )
            ).all()
        )

    return _run_on_app_event_loop(client, _read)


def test_applying_returns_409_when_no_state_has_found_the_pa_eligible(
    client, pa_auth_header, route_db_session, pa
):
    _run_on_app_event_loop(client, lambda: make_application(route_db_session, pa.practitioner))

    response = _apply(client, pa_auth_header, pa)

    assert (response.status_code, response.json()) == (
        409,
        {
            'code': 'NOT_ELIGIBLE_FOR_PRIVILEGES',
            'details': ['Your state has not found you eligible'],
        },
    )


def test_applying_returns_409_within_two_years_of_a_restriction_on_the_license(
    client, pa_auth_header, route_db_session, eligible_pa
):
    """ML §4.A(8): the bar applies while a restriction is in force and for two years after it ends."""
    application = _get_eligible_application(client, route_db_session, eligible_pa)

    async def _restrict_the_license() -> None:
        privilege = await make_privilege(
            route_db_session, await make_submitted_request(route_db_session, application)
        )
        await make_adverse_action(
            route_db_session,
            privilege,
            against=AdverseActionTarget.QUALIFYING_LICENSE,
            privilege_id=None,
            qualifying_license_id=application.qualifying_license_id,
            reporting_state_code='KS',
            effective_from=date(2026, 1, 1),
        )

    _run_on_app_event_loop(client, _restrict_the_license)

    response = _apply(client, pa_auth_header, eligible_pa)

    assert (response.status_code, response.json()) == (
        409,
        {
            'code': 'NOT_ELIGIBLE_FOR_PRIVILEGES',
            'details': ['Two years have not passed since a restriction on your license ended'],
        },
    )


def test_applying_returns_409_when_the_license_has_no_expiry_date(
    client, pa_auth_header, route_db_session, eligible_pa
):
    application = _get_eligible_application(client, route_db_session, eligible_pa)

    async def _clear_the_expiry() -> None:
        await route_db_session.execute(
            update(QualifyingLicense)
            .where(col(QualifyingLicense.id) == application.qualifying_license_id)
            .values(expires_on=None)
        )

    _run_on_app_event_loop(client, _clear_the_expiry)

    response = _apply(client, pa_auth_header, eligible_pa)

    assert (response.status_code, response.json()) == (
        409,
        {
            'code': 'NOT_ELIGIBLE_FOR_PRIVILEGES',
            'details': ['Your state has not recorded when your license expires'],
        },
    )


def test_applying_creates_a_request_awaiting_payment_per_state_with_its_attestations_and_proof(
    client, pa_auth_header, route_db_session, eligible_pa
):
    proof_id = _insert_upload(client, route_db_session, eligible_pa)

    response = _apply(
        client,
        pa_auth_header,
        eligible_pa,
        remote_state_codes=['OK', 'MO'],
        attestations=[*_GENERAL_ATTESTATIONS, _JURISPRUDENCE],
        proof_document_ids={'MO': proof_id},
    )

    assert response.status_code == 201
    missouri, oklahoma = _read_requests(client, route_db_session, eligible_pa)
    assert response.json()['data'] == [
        {'id': str(missouri.public_id), 'remote_state_code': 'MO', 'status': 'pending_payment'},
        {'id': str(oklahoma.public_id), 'remote_state_code': 'OK', 'status': 'pending_payment'},
    ]
    assert [
        (r.status, r.sworn_name, r.sworn_at is not None, r.ql_expires_on_snapshot)
        for r in (missouri, oklahoma)
    ] == [('pending_payment', 'Pat Assistant', True, date(2027, 12, 31))] * 2

    async def _read_what_was_recorded():
        attestations = (
            await route_db_session.execute(
                select(
                    PrivilegeRequestAttestation.privilege_request_id,
                    PrivilegeRequestAttestation.attestation_code,
                ).order_by(col(PrivilegeRequestAttestation.attestation_code))
            )
        ).all()
        proof = (
            await route_db_session.scalars(
                select(Document).where(col(Document.public_id) == proof_id)
            )
        ).one()
        events = (
            await route_db_session.execute(
                select(DomainEvent.type, DomainEvent.aggregate_id).where(
                    col(DomainEvent.type) == EventType.PRIVILEGE_SELECTED
                )
            )
        ).all()
        return attestations, (proof.owner_type, proof.owner_id), events

    attestations, proof_owner, events = _run_on_app_event_loop(client, _read_what_was_recorded)
    general = sorted(a['code'] for a in _GENERAL_ATTESTATIONS)
    assert sorted(attestations) == sorted(
        [(missouri.id, code) for code in general]
        + [(oklahoma.id, code) for code in [*general, 'jurisprudence']]
    )
    assert proof_owner == (DocumentOwnerType.PRIVILEGE_REQUEST, missouri.id)
    assert sorted(events) == sorted(
        [('privilege.selected', missouri.id), ('privilege.selected', oklahoma.id)]
    )


def test_applying_only_to_states_without_a_jurisprudence_attestation_does_not_ask_for_it(
    client, pa_auth_header, route_db_session, eligible_pa
):
    response = _apply(client, pa_auth_header, eligible_pa, remote_state_codes=['CO', 'NE'])

    assert response.status_code == 201
    assert [r.remote_state_code for r in _read_requests(client, route_db_session, eligible_pa)] == [
        'CO',
        'NE',
    ]


def test_applying_to_the_license_state_or_a_state_not_open_returns_409(
    client, pa_auth_header, route_db_session, eligible_pa
):
    response = _apply(client, pa_auth_header, eligible_pa, remote_state_codes=['KS', 'TX', 'CO'])

    assert (response.status_code, response.json()) == (
        409,
        {
            'code': 'STATE_NOT_AVAILABLE',
            'details': [
                'You cannot apply for a privilege in KS',
                'You cannot apply for a privilege in TX',
            ],
        },
    )
    assert _read_requests(client, route_db_session, eligible_pa) == []


def test_applying_again_to_a_state_with_a_request_awaiting_payment_returns_409(
    client, pa_auth_header, eligible_pa
):
    _apply(client, pa_auth_header, eligible_pa, remote_state_codes=['CO'])

    response = _apply(client, pa_auth_header, eligible_pa, remote_state_codes=['CO'])

    assert (response.status_code, response.json()['code']) == (409, 'STATE_NOT_AVAILABLE')


def test_applying_without_the_current_version_of_each_attestation_returns_409_naming_them(
    client, pa_auth_header, route_db_session, eligible_pa
):
    response = _apply(
        client,
        pa_auth_header,
        eligible_pa,
        remote_state_codes=['OK'],
        attestations=[
            {'code': 'patient_location_compliance', 'version': 2},
            {'code': 'supervision_compliance', 'version': 1},
            {'code': 'prescribing_compliance', 'version': 1},
        ],
    )

    assert (response.status_code, response.json()) == (
        409,
        {
            'code': 'ATTESTATIONS_OUT_OF_DATE',
            'details': [
                'patient_location_compliance',
                'adverse_action_self_report',
                'jurisprudence',
            ],
        },
    )
    assert _read_requests(client, route_db_session, eligible_pa) == []


def test_applying_without_a_proof_a_state_asks_for_or_with_one_it_does_not_returns_422(
    client, pa_auth_header, route_db_session, eligible_pa
):
    proof_id = _insert_upload(client, route_db_session, eligible_pa)

    response = _apply(
        client,
        pa_auth_header,
        eligible_pa,
        remote_state_codes=['MO', 'CO'],
        proof_document_ids={'CO': proof_id},
    )

    assert (response.status_code, response.json()) == (
        422,
        {
            'code': 'VALIDATION_ERROR',
            'details': ['Send the proof MO asks for', 'CO asks for no proof'],
        },
    )


def test_applying_with_one_proof_for_two_states_returns_422(
    client, pa_auth_header, route_db_session, eligible_pa
):
    async def _ask_oklahoma_for_proof_too() -> None:
        await route_db_session.execute(
            update(State)
            .where(col(State.code) == 'OK')
            .values(jurisprudence_requirement=ProofRequirement.PROOF_UPLOAD)
        )

    _run_on_app_event_loop(client, _ask_oklahoma_for_proof_too)
    proof_id = _insert_upload(client, route_db_session, eligible_pa)

    response = _apply(
        client,
        pa_auth_header,
        eligible_pa,
        remote_state_codes=['MO', 'OK'],
        proof_document_ids={'MO': proof_id, 'OK': proof_id},
    )

    assert (response.status_code, response.json()) == (
        422,
        {'code': 'VALIDATION_ERROR', 'details': ['Send a separate document for each state']},
    )


def test_applying_with_a_proof_whose_scan_has_not_finished_returns_409(
    client, pa_auth_header, route_db_session, eligible_pa
):
    proof_id = _insert_upload(client, route_db_session, eligible_pa, scan_status=ScanStatus.PENDING)

    response = _apply(
        client,
        pa_auth_header,
        eligible_pa,
        remote_state_codes=['MO'],
        proof_document_ids={'MO': proof_id},
    )

    assert (response.status_code, response.json()) == (
        409,
        {'code': 'DOCUMENT_NOT_CLEAN', 'details': ['jurisprudence.pdf']},
    )


def test_options_list_the_live_states_with_a_fee_except_the_license_state_and_those_held_or_applied_to(
    client, pa_auth_header, route_db_session, eligible_pa
):
    application = _get_eligible_application(client, route_db_session, eligible_pa)

    async def _hold_nebraska_and_apply_to_colorado() -> None:
        await make_privilege(
            route_db_session,
            await make_submitted_request(route_db_session, application, remote_state_code='NE'),
        )
        await make_submitted_request(
            route_db_session,
            application,
            remote_state_code='CO',
            status=PrivilegeRequestStatus.PENDING_PAYMENT,
            submitted_at=None,
        )

    _run_on_app_event_loop(client, _hold_nebraska_and_apply_to_colorado)

    response = client.get(_OPTIONS_ENDPOINT, headers=pa_auth_header(eligible_pa.email))

    assert response.status_code == 200
    assert response.json()['data'] == {
        'eligible_since': '2026-06-01T00:00:00Z',
        'qualifying_license_state_code': 'KS',
        'qualifying_license_expires_on': '2027-12-31',
        'states': [
            {
                'code': 'MO',
                'name': 'Missouri',
                'privilege_fee_cents': 12_500,
                'administrative_fee_cents': 1_000,
                'jurisprudence_requirement': 'proof_upload',
                'practice_requirements_url': None,
            },
            {
                'code': 'OK',
                'name': 'Oklahoma',
                'privilege_fee_cents': 10_000,
                'administrative_fee_cents': 1_000,
                'jurisprudence_requirement': 'attestation',
                'practice_requirements_url': 'https://ok.example/pa-practice',
            },
        ],
        'held_or_applied_to': ['CO', 'NE'],
        'not_open': ['IA', 'TX'],
        'max_states': 20,
    }


def test_awaiting_payment_lists_each_unpaid_request_with_its_fees_and_the_total(
    client, pa_auth_header, route_db_session, eligible_pa
):
    application = _get_eligible_application(client, route_db_session, eligible_pa)
    _run_on_app_event_loop(
        client,
        lambda: make_submitted_request(route_db_session, application, remote_state_code='NE'),
    )
    _apply(client, pa_auth_header, eligible_pa, remote_state_codes=['CO'])
    [colorado, _] = _read_requests(client, route_db_session, eligible_pa)

    response = client.get(_AWAITING_PAYMENT_ENDPOINT, headers=pa_auth_header(eligible_pa.email))

    assert response.status_code == 200
    assert response.json()['data'] == {
        'requests': [
            {
                'id': str(colorado.public_id),
                'remote_state_code': 'CO',
                'expires_on': '2027-12-31',
                'fees': [
                    {
                        'paid_to_state_code': 'CO',
                        'description': 'Colorado Compact Privilege fee',
                        'amount_cents': 9_000,
                    },
                    {
                        'paid_to_state_code': None,
                        'description': 'PA Compact Administrative Fee (Colorado)',
                        'amount_cents': 1_000,
                    },
                ],
            }
        ],
        'total_cents': 10_000,
    }
