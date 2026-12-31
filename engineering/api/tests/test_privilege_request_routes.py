"""Applying for privileges: the states a PA can choose, applying, and what the requests awaiting payment cost."""

from dataclasses import dataclass
from datetime import date
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.__main__ import app
from licensing_api.dependencies import get_payment_provider
from licensing_api.repo.adverse_action import AdverseActionTarget
from licensing_api.repo.attestation import PrivilegeRequestAttestation
from licensing_api.repo.document import Document, DocumentOwnerType, ScanStatus
from licensing_api.repo.domain_event import EventType
from licensing_api.repo.participation_application import ParticipationApplication
from licensing_api.repo.practitioner import Practitioner
from licensing_api.repo.privilege_request import PrivilegeRequestStatus
from licensing_api.repo.qualifying_license import LicenseStatus, QualifyingLicense
from licensing_api.repo.state import ProofRequirement, State
from licensing_api.repo.transaction import Transaction, TransactionStatus
from licensing_api.stripe_payments import StripePayments, create_stripe_payments
from tests.conftest import TEST_SETTINGS, AuthHeaderBuilder
from tests.factories import (
    make_adverse_action,
    make_application,
    make_eligible_application,
    make_pa_with_sign_in_email,
    make_privilege,
    make_privilege_fee,
    make_submitted_request,
)
from tests.route_helpers import (
    fetch_event_types_about_records_on_app_event_loop,
    fetch_privilege_requests_of_practitioner,
    run_on_app_event_loop,
)

_PRIVILEGE_REQUEST_OPTIONS_ENDPOINT = '/api/me/privilege-requests/options'
_PRIVILEGE_REQUESTS_ENDPOINT = '/api/me/privilege-requests'
_REQUESTS_AWAITING_PAYMENT_ENDPOINT = '/api/me/privilege-requests/awaiting-payment'
_CHECKOUT_ENDPOINT = '/api/me/payments/checkout'

# Live members with a privilege fee: Oklahoma asks for the jurisprudence attestation, Missouri
# for an uploaded proof, and Colorado and Nebraska for neither.
_PRIVILEGE_FEES_CENTS = {'OK': 10_000, 'MO': 12_500, 'CO': 9_000, 'NE': 8_000}
# The fee the Commission charges on each privilege, whatever the state.
_ADMINISTRATIVE_FEE_CENTS = 1_000
# The statements a PA accepts whichever states they apply to, at their current version.
_ATTESTATIONS_FOR_EVERY_STATE = [
    {'code': 'patient_location_compliance', 'version': 1},
    {'code': 'supervision_compliance', 'version': 1},
    {'code': 'prescribing_compliance', 'version': 1},
    {'code': 'adverse_action_self_report', 'version': 1},
]
# The statement a PA also accepts when a state they apply to asks for it.
_JURISPRUDENCE_ATTESTATION = {'code': 'jurisprudence', 'version': 1}


@dataclass(frozen=True)
class _PaWithEmail:
    """A PA's practitioner row and the email they sign in with."""

    email: str
    practitioner: Practitioner


async def _set_up_member_states(session: AsyncSession) -> None:
    """Make Kansas and the states with a fee live, Iowa live with no fee, and Texas a member that is not live. No other state is a member."""
    await session.execute(update(State).values(is_member=False, is_live=False))
    live_state_codes = ['KS', 'IA', *_PRIVILEGE_FEES_CENTS]
    await session.execute(
        update(State)
        .where(col(State.code).in_(live_state_codes))
        .values(is_member=True, is_live=True, can_be_qualifying_license_state=True)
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
    # A fee with no state code is the Commission's.
    for state_code, fee_cents in [
        *_PRIVILEGE_FEES_CENTS.items(),
        (None, _ADMINISTRATIVE_FEE_CENTS),
    ]:
        await make_privilege_fee(session, state_code, fee_cents, effective_from=date(2020, 1, 1))


@pytest.fixture
def pa(client: TestClient, route_db_session: AsyncSession) -> _PaWithEmail:
    """Set up the member states and their fees, and insert a PA with no application."""

    async def _set_up_member_states_and_make_pa() -> _PaWithEmail:
        await _set_up_member_states(route_db_session)
        return _PaWithEmail(*await make_pa_with_sign_in_email(route_db_session))

    return run_on_app_event_loop(client, _set_up_member_states_and_make_pa)


@pytest.fixture
def eligible_pa(
    client: TestClient, route_db_session: AsyncSession, pa: _PaWithEmail
) -> _PaWithEmail:
    """Return ``pa`` after inserting an application that Kansas found eligible on 2026-06-01, with a Kansas license that expires on 2027-12-31."""
    run_on_app_event_loop(
        client, lambda: make_eligible_application(route_db_session, pa.practitioner)
    )
    return pa


def _fetch_application_of_pa(
    client: TestClient, session: AsyncSession, pa: _PaWithEmail
) -> ParticipationApplication:
    """Return the one application the PA has."""

    async def _fetch_application() -> ParticipationApplication:
        return (
            await session.scalars(
                select(ParticipationApplication).where(
                    col(ParticipationApplication.practitioner_id) == pa.practitioner.id
                )
            )
        ).one()

    return run_on_app_event_loop(client, _fetch_application)


def _insert_uploaded_jurisprudence_proof(
    client: TestClient, session: AsyncSession, pa: _PaWithEmail, **document_overrides: object
) -> str:
    """Insert a PDF the PA uploaded as jurisprudence proof and has not attached yet, and return its public ID. Its malware scan found it clean unless ``document_overrides`` says otherwise."""

    async def _insert_document() -> str:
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
                    **document_overrides,
                }
            )
        )
        await session.flush()
        return str(public_id)

    return run_on_app_event_loop(client, _insert_document)


def _apply_for_privileges(
    client: TestClient,
    pa_auth_header: AuthHeaderBuilder,
    pa: _PaWithEmail,
    **request_body_overrides: object,
) -> httpx.Response:
    """Apply as ``pa``: to Colorado, with the statements every state asks for and no proof, unless ``request_body_overrides`` says otherwise."""
    request_body = {
        'remote_state_codes': ['CO'],
        'attestations': _ATTESTATIONS_FOR_EVERY_STATE,
        'sworn': True,
        'sworn_name': 'Pat Assistant',
        'proof_document_ids': {},
        **request_body_overrides,
    }
    return client.post(
        _PRIVILEGE_REQUESTS_ENDPOINT, json=request_body, headers=pa_auth_header(pa.email)
    )


def _set_qualifying_license_columns(
    client: TestClient, session: AsyncSession, pa: _PaWithEmail, **column_values: object
) -> None:
    """Change columns of the Kansas license the PA's application rests on."""
    application = _fetch_application_of_pa(client, session, pa)

    async def _update_qualifying_license() -> None:
        await session.execute(
            update(QualifyingLicense)
            .where(col(QualifyingLicense.id) == application.qualifying_license_id)
            .values(**column_values)
        )

    run_on_app_event_loop(client, _update_qualifying_license)


def test_applying_returns_409_when_no_state_has_found_the_pa_eligible(
    client, pa_auth_header, route_db_session, pa
):
    run_on_app_event_loop(client, lambda: make_application(route_db_session, pa.practitioner))

    response = _apply_for_privileges(client, pa_auth_header, pa)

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
    application = _fetch_application_of_pa(client, route_db_session, eligible_pa)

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

    run_on_app_event_loop(client, _restrict_the_license)

    response = _apply_for_privileges(client, pa_auth_header, eligible_pa)

    assert (response.status_code, response.json()) == (
        409,
        {
            'code': 'NOT_ELIGIBLE_FOR_PRIVILEGES',
            'details': ['Two years have not passed since a restriction on your license ended'],
        },
    )


@pytest.mark.parametrize(
    'license_change',
    [
        {'expires_on': date(2025, 12, 31)},
        {'state_reported_status': LicenseStatus.INACTIVE},
        {'terminated_on': date(2026, 1, 1)},
    ],
    ids=['expired', 'reported_inactive', 'terminated'],
)
def test_applying_returns_409_when_the_license_is_not_active(
    client, pa_auth_header, route_db_session, eligible_pa, license_change
):
    _set_qualifying_license_columns(client, route_db_session, eligible_pa, **license_change)

    response = _apply_for_privileges(client, pa_auth_header, eligible_pa)

    assert (response.status_code, response.json()) == (
        409,
        {'code': 'NOT_ELIGIBLE_FOR_PRIVILEGES', 'details': ['Your license is not active']},
    )
    assert (
        fetch_privilege_requests_of_practitioner(client, route_db_session, eligible_pa.practitioner)
        == []
    )


def test_applying_returns_409_when_the_license_has_no_expiry_date(
    client, pa_auth_header, route_db_session, eligible_pa
):
    application = _fetch_application_of_pa(client, route_db_session, eligible_pa)

    async def _clear_the_expiry() -> None:
        await route_db_session.execute(
            update(QualifyingLicense)
            .where(col(QualifyingLicense.id) == application.qualifying_license_id)
            .values(expires_on=None)
        )

    run_on_app_event_loop(client, _clear_the_expiry)

    response = _apply_for_privileges(client, pa_auth_header, eligible_pa)

    assert (response.status_code, response.json()) == (
        409,
        {
            'code': 'NOT_ELIGIBLE_FOR_PRIVILEGES',
            'details': ['Your state has not recorded when your license expires'],
        },
    )


def _apply_to_missouri_and_oklahoma_with_a_proof_for_missouri(
    client: TestClient,
    pa_auth_header: AuthHeaderBuilder,
    session: AsyncSession,
    eligible_pa: _PaWithEmail,
) -> tuple[httpx.Response, str]:
    """Apply to the state that asks for an uploaded proof and the state that asks for the jurisprudence statement. Return the response and the proof's public ID."""
    proof_public_id = _insert_uploaded_jurisprudence_proof(client, session, eligible_pa)
    response = _apply_for_privileges(
        client,
        pa_auth_header,
        eligible_pa,
        remote_state_codes=['OK', 'MO'],
        attestations=[*_ATTESTATIONS_FOR_EVERY_STATE, _JURISPRUDENCE_ATTESTATION],
        proof_document_ids={'MO': proof_public_id},
    )
    return response, proof_public_id


def test_applying_returns_201_and_stores_a_request_awaiting_payment_for_each_state(
    client, pa_auth_header, route_db_session, eligible_pa
):
    response, _ = _apply_to_missouri_and_oklahoma_with_a_proof_for_missouri(
        client, pa_auth_header, route_db_session, eligible_pa
    )

    mo_request, ok_request = fetch_privilege_requests_of_practitioner(
        client, route_db_session, eligible_pa.practitioner
    )
    assert (response.status_code, response.json()) == (
        201,
        {
            'data': [
                {
                    'id': str(mo_request.public_id),
                    'remote_state_code': 'MO',
                    'status': 'pending_payment',
                },
                {
                    'id': str(ok_request.public_id),
                    'remote_state_code': 'OK',
                    'status': 'pending_payment',
                },
            ]
        },
    )
    # Each request keeps the name the PA swore under, when, and the expiry date of the Kansas
    # license on the day they applied, which eligible_pa sets to 2027-12-31.
    assert [
        (
            request.status,
            request.sworn_name,
            request.sworn_at is not None,
            request.ql_expires_on_snapshot,
        )
        for request in (mo_request, ok_request)
    ] == [('pending_payment', 'Pat Assistant', True, date(2027, 12, 31))] * 2


def test_applying_records_for_each_request_the_statements_its_state_asks_for(
    client, pa_auth_header, route_db_session, eligible_pa
):
    _apply_to_missouri_and_oklahoma_with_a_proof_for_missouri(
        client, pa_auth_header, route_db_session, eligible_pa
    )

    async def _fetch_request_id_and_code_of_every_attestation() -> list[tuple[int, str]]:
        attestations = await route_db_session.execute(
            select(
                PrivilegeRequestAttestation.privilege_request_id,
                PrivilegeRequestAttestation.attestation_code,
            )
        )
        return [(request_id, code) for request_id, code in attestations.all()]

    mo_request, ok_request = fetch_privilege_requests_of_practitioner(
        client, route_db_session, eligible_pa.practitioner
    )
    codes_for_every_state = [attestation['code'] for attestation in _ATTESTATIONS_FOR_EVERY_STATE]
    # Only Oklahoma asks for the jurisprudence statement; Missouri asks for a proof in its place.
    assert sorted(
        run_on_app_event_loop(client, _fetch_request_id_and_code_of_every_attestation)
    ) == sorted(
        [(mo_request.id, code) for code in codes_for_every_state]
        + [(ok_request.id, code) for code in [*codes_for_every_state, 'jurisprudence']]
    )


def test_applying_attaches_the_proof_to_the_request_for_the_state_that_asked_for_it(
    client, pa_auth_header, route_db_session, eligible_pa
):
    _, proof_public_id = _apply_to_missouri_and_oklahoma_with_a_proof_for_missouri(
        client, pa_auth_header, route_db_session, eligible_pa
    )

    async def _fetch_proof_owner() -> tuple[str | None, int | None]:
        proof = (
            await route_db_session.scalars(
                select(Document).where(col(Document.public_id) == proof_public_id)
            )
        ).one()
        return proof.owner_type, proof.owner_id

    mo_request, _ = fetch_privilege_requests_of_practitioner(
        client, route_db_session, eligible_pa.practitioner
    )
    assert run_on_app_event_loop(client, _fetch_proof_owner) == (
        DocumentOwnerType.PRIVILEGE_REQUEST,
        mo_request.id,
    )


def test_applying_records_one_privilege_selected_event_for_each_request(
    client, pa_auth_header, route_db_session, eligible_pa
):
    _apply_to_missouri_and_oklahoma_with_a_proof_for_missouri(
        client, pa_auth_header, route_db_session, eligible_pa
    )

    mo_request, ok_request = fetch_privilege_requests_of_practitioner(
        client, route_db_session, eligible_pa.practitioner
    )
    assert [
        fetch_event_types_about_records_on_app_event_loop(client, route_db_session, request)
        for request in (mo_request, ok_request)
    ] == [['privilege.selected'], ['privilege.selected']]


def test_applying_without_the_jurisprudence_statement_to_states_that_do_not_ask_for_it_returns_201(
    client, pa_auth_header, route_db_session, eligible_pa
):
    response = _apply_for_privileges(
        client,
        pa_auth_header,
        eligible_pa,
        remote_state_codes=['CO', 'NE'],
        attestations=_ATTESTATIONS_FOR_EVERY_STATE,
    )

    co_request, ne_request = fetch_privilege_requests_of_practitioner(
        client, route_db_session, eligible_pa.practitioner
    )
    assert (response.status_code, response.json()) == (
        201,
        {
            'data': [
                {
                    'id': str(co_request.public_id),
                    'remote_state_code': 'CO',
                    'status': 'pending_payment',
                },
                {
                    'id': str(ne_request.public_id),
                    'remote_state_code': 'NE',
                    'status': 'pending_payment',
                },
            ]
        },
    )


def test_applying_to_several_states_returns_409_naming_each_one_the_pa_cannot_apply_to(
    client, pa_auth_header, route_db_session, eligible_pa
):
    # Kansas is the state of the PA's qualifying license, and Texas is a member that is not
    # live. Colorado is open, but nothing is saved for it.
    response = _apply_for_privileges(
        client, pa_auth_header, eligible_pa, remote_state_codes=['KS', 'TX', 'CO']
    )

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
    assert (
        fetch_privilege_requests_of_practitioner(client, route_db_session, eligible_pa.practitioner)
        == []
    )


def test_applying_again_to_a_state_with_a_request_awaiting_payment_withdraws_it_and_returns_201(
    client, pa_auth_header, route_db_session, eligible_pa
):
    _apply_for_privileges(client, pa_auth_header, eligible_pa, remote_state_codes=['CO'])

    response = _apply_for_privileges(client, pa_auth_header, eligible_pa, remote_state_codes=['CO'])

    earlier_request, later_request = fetch_privilege_requests_of_practitioner(
        client, route_db_session, eligible_pa.practitioner
    )
    assert response.status_code == 201
    assert [
        (request.remote_state_code, request.status, request.withdrawn_at is not None)
        for request in (earlier_request, later_request)
    ] == [
        ('CO', PrivilegeRequestStatus.WITHDRAWN, True),
        ('CO', PrivilegeRequestStatus.PENDING_PAYMENT, False),
    ]
    assert fetch_event_types_about_records_on_app_event_loop(
        client, route_db_session, earlier_request
    ) == [
        EventType.PRIVILEGE_SELECTED,
        EventType.PRIVILEGE_WITHDRAWN,
    ]


def test_applying_again_to_a_state_marks_the_open_checkout_for_its_unpaid_request_as_expired(
    client, pa_auth_header, route_db_session, eligible_pa
):
    [earlier_request] = _apply_for_privileges(
        client, pa_auth_header, eligible_pa, remote_state_codes=['CO']
    ).json()['data']
    checkout = client.post(
        _CHECKOUT_ENDPOINT,
        json={'privilege_request_ids': [earlier_request['id']]},
        headers=pa_auth_header(eligible_pa.email),
    ).json()['data']

    _apply_for_privileges(client, pa_auth_header, eligible_pa, remote_state_codes=['CO'])

    async def _fetch_checkout_transaction_status() -> str:
        transaction_statuses = await route_db_session.scalars(
            select(Transaction.status)
            .where(col(Transaction.public_id) == checkout['transaction_id'])
            .execution_options(populate_existing=True)
        )
        return transaction_statuses.one()

    assert (
        run_on_app_event_loop(client, _fetch_checkout_transaction_status)
        == TransactionStatus.EXPIRED
    )


def test_applying_again_to_a_state_with_a_paid_request_awaiting_a_decision_returns_409(
    client, pa_auth_header, route_db_session, eligible_pa
):
    application = _fetch_application_of_pa(client, route_db_session, eligible_pa)
    run_on_app_event_loop(
        client,
        lambda: make_submitted_request(route_db_session, application, remote_state_code='CO'),
    )

    response = _apply_for_privileges(client, pa_auth_header, eligible_pa, remote_state_codes=['CO'])

    assert (response.status_code, response.json()) == (
        409,
        {'code': 'STATE_NOT_AVAILABLE', 'details': ['You cannot apply for a privilege in CO']},
    )


def test_applying_without_the_current_version_of_each_attestation_returns_409_naming_them(
    client, pa_auth_header, route_db_session, eligible_pa
):
    # Version 2 of the first statement is not the current one, and the form leaves out the
    # adverse action statement and the jurisprudence statement Oklahoma asks for.
    response = _apply_for_privileges(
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
    assert (
        fetch_privilege_requests_of_practitioner(client, route_db_session, eligible_pa.practitioner)
        == []
    )


def test_applying_without_the_proof_a_state_asks_for_returns_422(
    client, pa_auth_header, route_db_session, eligible_pa
):
    response = _apply_for_privileges(
        client, pa_auth_header, eligible_pa, remote_state_codes=['MO'], proof_document_ids={}
    )

    assert (response.status_code, response.json()) == (
        422,
        {'code': 'VALIDATION_ERROR', 'details': ['Send the proof MO asks for']},
    )


def test_applying_with_a_proof_for_a_state_that_asks_for_none_returns_422(
    client, pa_auth_header, route_db_session, eligible_pa
):
    proof_public_id = _insert_uploaded_jurisprudence_proof(client, route_db_session, eligible_pa)

    response = _apply_for_privileges(
        client,
        pa_auth_header,
        eligible_pa,
        remote_state_codes=['CO'],
        proof_document_ids={'CO': proof_public_id},
    )

    assert (response.status_code, response.json()) == (
        422,
        {'code': 'VALIDATION_ERROR', 'details': ['CO asks for no proof']},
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

    run_on_app_event_loop(client, _ask_oklahoma_for_proof_too)
    proof_public_id = _insert_uploaded_jurisprudence_proof(client, route_db_session, eligible_pa)

    response = _apply_for_privileges(
        client,
        pa_auth_header,
        eligible_pa,
        remote_state_codes=['MO', 'OK'],
        proof_document_ids={'MO': proof_public_id, 'OK': proof_public_id},
    )

    assert (response.status_code, response.json()) == (
        422,
        {'code': 'VALIDATION_ERROR', 'details': ['Send a separate document for each state']},
    )


def test_applying_with_a_proof_whose_scan_has_not_finished_returns_409(
    client, pa_auth_header, route_db_session, eligible_pa
):
    proof_public_id = _insert_uploaded_jurisprudence_proof(
        client, route_db_session, eligible_pa, scan_status=ScanStatus.PENDING
    )

    response = _apply_for_privileges(
        client,
        pa_auth_header,
        eligible_pa,
        remote_state_codes=['MO'],
        proof_document_ids={'MO': proof_public_id},
    )

    assert (response.status_code, response.json()) == (
        409,
        {'code': 'DOCUMENT_NOT_CLEAN', 'details': ['jurisprudence.pdf']},
    )


def _apply_and_start_checkout_for_colorado(
    client: TestClient, pa_auth_header: AuthHeaderBuilder, pa: _PaWithEmail
) -> None:
    [request] = _apply_for_privileges(client, pa_auth_header, pa, remote_state_codes=['CO']).json()[
        'data'
    ]
    client.post(
        _CHECKOUT_ENDPOINT,
        json={'privilege_request_ids': [request['id']]},
        headers=pa_auth_header(pa.email),
    )


def _apply_to_colorado_with_payment_provider(
    client: TestClient,
    pa_auth_header: AuthHeaderBuilder,
    pa: _PaWithEmail,
    payment_provider: StripePayments,
) -> httpx.Response:
    """Apply to Colorado while the app uses ``payment_provider`` in place of the Stripe mock."""
    app.dependency_overrides[get_payment_provider] = lambda: payment_provider
    try:
        return _apply_for_privileges(client, pa_auth_header, pa, remote_state_codes=['CO'])
    finally:
        app.dependency_overrides.pop(get_payment_provider)


def test_applying_again_when_stripe_cannot_be_reached_to_end_the_open_checkout_returns_503(
    client, pa_auth_header, route_db_session, eligible_pa, stripe_payments_that_cannot_reach_stripe
):
    _apply_and_start_checkout_for_colorado(client, pa_auth_header, eligible_pa)

    response = _apply_to_colorado_with_payment_provider(
        client, pa_auth_header, eligible_pa, stripe_payments_that_cannot_reach_stripe
    )

    assert (response.status_code, response.json()) == (
        503,
        {
            'code': 'PAYMENT_PROVIDER_UNAVAILABLE',
            'details': [
                'Your earlier payment page could not be closed. Try again in a few minutes.'
            ],
        },
    )
    assert [
        request.status
        for request in fetch_privilege_requests_of_practitioner(
            client, route_db_session, eligible_pa.practitioner
        )
    ] == [PrivilegeRequestStatus.PENDING_PAYMENT]


def test_applying_again_when_stripe_refuses_to_end_the_open_checkout_returns_500(
    client, pa_auth_header, route_db_session, eligible_pa
):
    _apply_and_start_checkout_for_colorado(client, pa_auth_header, eligible_pa)
    stripe_with_a_wrong_secret_key = create_stripe_payments(
        TEST_SETTINGS.model_copy(update={'stripe_secret_key': 'sk_test_wrong'})
    )

    response = _apply_to_colorado_with_payment_provider(
        client, pa_auth_header, eligible_pa, stripe_with_a_wrong_secret_key
    )

    assert (response.status_code, response.json()) == (
        500,
        {'code': 'INTERNAL_ERROR', 'details': ['Internal server error']},
    )
    assert [
        request.status
        for request in fetch_privilege_requests_of_practitioner(
            client, route_db_session, eligible_pa.practitioner
        )
    ] == [PrivilegeRequestStatus.PENDING_PAYMENT]


def test_options_list_the_live_states_with_a_fee_except_the_license_state_and_those_held_or_applied_to(
    client, pa_auth_header, route_db_session, eligible_pa
):
    application = _fetch_application_of_pa(client, route_db_session, eligible_pa)

    async def _hold_nebraska_and_pay_for_colorado() -> None:
        await make_privilege(
            route_db_session,
            await make_submitted_request(route_db_session, application, remote_state_code='NE'),
        )
        await make_submitted_request(route_db_session, application, remote_state_code='CO')

    run_on_app_event_loop(client, _hold_nebraska_and_pay_for_colorado)

    response = client.get(
        _PRIVILEGE_REQUEST_OPTIONS_ENDPOINT, headers=pa_auth_header(eligible_pa.email)
    )

    # eligible_pa sets the eligibility date and the license's state and expiry. Iowa has no fee
    # and Texas is not live, so neither is open.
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


def test_options_list_a_state_where_the_pa_has_only_an_unpaid_request(
    client, pa_auth_header, route_db_session, eligible_pa
):
    application = _fetch_application_of_pa(client, route_db_session, eligible_pa)
    run_on_app_event_loop(
        client,
        lambda: make_submitted_request(
            route_db_session,
            application,
            remote_state_code='CO',
            status=PrivilegeRequestStatus.PENDING_PAYMENT,
            submitted_at=None,
        ),
    )

    options = client.get(
        _PRIVILEGE_REQUEST_OPTIONS_ENDPOINT, headers=pa_auth_header(eligible_pa.email)
    ).json()['data']

    assert ([state['code'] for state in options['states']], options['held_or_applied_to']) == (
        ['CO', 'MO', 'NE', 'OK'],
        [],
    )


def test_awaiting_payment_lists_each_unpaid_request_with_its_fees_and_the_total(
    client, pa_auth_header, route_db_session, eligible_pa
):
    application = _fetch_application_of_pa(client, route_db_session, eligible_pa)
    run_on_app_event_loop(
        client,
        lambda: make_submitted_request(route_db_session, application, remote_state_code='NE'),
    )
    _apply_for_privileges(client, pa_auth_header, eligible_pa, remote_state_codes=['CO'])
    [co_unpaid_request, _ne_paid_request] = fetch_privilege_requests_of_practitioner(
        client, route_db_session, eligible_pa.practitioner
    )

    response = client.get(
        _REQUESTS_AWAITING_PAYMENT_ENDPOINT, headers=pa_auth_header(eligible_pa.email)
    )

    assert response.status_code == 200
    assert response.json()['data'] == {
        'requests': [
            {
                'id': str(co_unpaid_request.public_id),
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
