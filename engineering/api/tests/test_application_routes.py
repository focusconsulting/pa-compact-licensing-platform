"""A PA's application routes: draft, save, attestations, submit, resubmit, withdraw."""

from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.context import ChangeContext
from licensing_api.repo import history
from licensing_api.repo.application_transition import move_application_to_status
from licensing_api.repo.attestation import Attestation, ParticipationApplicationAttestation
from licensing_api.repo.document import Document, DocumentOwnerType, ScanStatus
from licensing_api.repo.domain_event import EventType, emit_event
from licensing_api.repo.history import ParticipationApplicationHistory
from licensing_api.repo.participation_application import (
    ApplicationStatus,
    ParticipationApplication,
)
from licensing_api.repo.practitioner import Practitioner
from licensing_api.repo.state import State
from licensing_api.repo.user import User
from tests.conftest import AuthHeaderBuilder
from tests.event_helpers import fetch_event_types_about_records
from tests.factories import (
    get_system_user_id,
    make_application,
    make_eligible_application,
    make_practitioner,
    make_user,
)
from tests.route_helpers import make_pa_with_sign_in_email_on_app_event_loop, run_on_app_event_loop

_APPLICATIONS_ENDPOINT_PREFIX = '/api/me/applications'
_SWORN_STATEMENT = {'sworn': True, 'sworn_name': 'Pat Assistant'}
# The four attestations a participation application needs, in the order the form shows them.
_PARTICIPATION_ATTESTATION_CODES = [
    'service_of_process',
    'no_pending_investigation',
    'background_check',
    'truthfulness',
]
_INFORMATION_REQUEST_NOTE = 'Upload your NCCPA certificate.'


@pytest.fixture
def pa(
    client: TestClient, route_db_session: AsyncSession, ks_and_ok_live_members: None
) -> tuple[str, Practitioner]:
    """Insert a PA, with Kansas and Oklahoma live members of the compact. Return the PA's sign-in email and practitioner record."""
    return make_pa_with_sign_in_email_on_app_event_loop(client, route_db_session)


def _build_application_url(application_id: str) -> str:
    """Return the path of the PA's own application with this ID."""
    return f'{_APPLICATIONS_ENDPOINT_PREFIX}/{application_id}'


def _start_application(
    client: TestClient, pa_auth_header: AuthHeaderBuilder, email: str, state_code: str
) -> dict:
    """Start a draft application through the route, with ``state_code`` as the state of qualifying license, and return the response's data."""
    response = client.post(
        _APPLICATIONS_ENDPOINT_PREFIX,
        json={'qualifying_license_state_code': state_code},
        headers=pa_auth_header(email),
    )
    assert response.status_code == 201, response.json()
    return response.json()['data']


def _accept_all_attestations(
    client: TestClient, pa_auth_header: AuthHeaderBuilder, email: str, application_id: str
) -> None:
    """Accept the current version of every participation attestation on the application, through the route."""
    current = client.get('/api/public/attestations', params={'applies_to': 'participation'}).json()[
        'data'
    ]
    for attestation in current:
        response = client.post(
            f'{_build_application_url(application_id)}/attestations',
            json={'code': attestation['code'], 'version': attestation['version']},
            headers=pa_auth_header(email),
        )
        assert response.status_code == 201, response.json()


def _start_application_with_accepted_attestations(
    client: TestClient, pa_auth_header: AuthHeaderBuilder, email: str
) -> dict:
    """Start a Kansas draft that is ready to submit: every attestation is accepted. Return the draft as it was when started."""
    application = _start_application(client, pa_auth_header, email, 'KS')
    _accept_all_attestations(client, pa_auth_header, email, application['id'])
    return application


def _submit_application(
    client: TestClient,
    pa_auth_header: AuthHeaderBuilder,
    email: str,
    application_id: str,
    **body_overrides: object,
) -> httpx.Response:
    """Post the sworn statement to the application's submit route, with ``body_overrides`` replacing or adding fields, and return the response."""
    return client.post(
        f'{_build_application_url(application_id)}/submit',
        json={**_SWORN_STATEMENT, **body_overrides},
        headers=pa_auth_header(email),
    )


def _read_application(
    client: TestClient, pa_auth_header: AuthHeaderBuilder, email: str, application_id: str
) -> dict:
    """Read the application through the route as the PA with ``email``, and return the response's data."""
    response = client.get(_build_application_url(application_id), headers=pa_auth_header(email))
    assert response.status_code == 200, response.json()
    return response.json()['data']


async def _fetch_application(
    session: AsyncSession, application_id: str
) -> ParticipationApplication:
    """Return the application's database row, found by the ID the route returned."""
    statement = select(ParticipationApplication).where(
        col(ParticipationApplication.public_id) == UUID(application_id)
    )
    return (await session.scalars(statement)).one()


def _fetch_application_status(
    client: TestClient, session: AsyncSession, application_id: str
) -> str:
    """Return the status in the application's database row."""
    return run_on_app_event_loop(client, lambda: _fetch_application(session, application_id)).status


def _fetch_application_event_types(
    client: TestClient, session: AsyncSession, application_id: str
) -> list[str]:
    """Return the type of each event recorded about the application with the public ID ``application_id``, oldest first."""

    async def _fetch_application_then_its_event_types() -> list[str]:
        application = await _fetch_application(session, application_id)
        return await fetch_event_types_about_records(session, application)

    return run_on_app_event_loop(client, _fetch_application_then_its_event_types)


def _fetch_application_history(
    client: TestClient, session: AsyncSession, application_id: str
) -> list[ParticipationApplicationHistory]:
    """Return the application's history rows, oldest first."""

    async def _select_application_history() -> list[ParticipationApplicationHistory]:
        application = await _fetch_application(session, application_id)
        statement = (
            select(ParticipationApplicationHistory)
            .where(col(ParticipationApplicationHistory.entity_id) == application.id)
            .order_by(col(ParticipationApplicationHistory.id))
        )
        return list((await session.scalars(statement)).all())

    return run_on_app_event_loop(client, _select_application_history)


def _get_updated_fields(history_row: ParticipationApplicationHistory) -> dict[str, Any]:
    """Return the fields the history row recorded as set or changed, with their new values."""
    assert history_row.updated is not None
    return history_row.updated


def _set_application_fields(
    client: TestClient, session: AsyncSession, application_id: str, **fields: object
) -> None:
    """Write ``fields`` straight to the application's row, with no history and no event.

    Tests use it to give an application a status or date that no route of the PA's can give it.
    A status other than draft also gets the sworn statement the database requires of it.
    """
    if fields.get('status', 'draft') != 'draft':
        fields.setdefault('sworn_name', 'Pat Assistant')
        fields.setdefault('sworn_at', datetime.now(timezone.utc))

    async def _update_application_row() -> None:
        application = await _fetch_application(session, application_id)
        await session.execute(
            update(ParticipationApplication)
            .where(col(ParticipationApplication.id) == application.id)
            .values(**fields)
        )
        session.expunge_all()

    run_on_app_event_loop(client, _update_application_row)


def _insert_document_uploaded_by(
    client: TestClient, session: AsyncSession, practitioner: Practitioner, **overrides: object
) -> str:
    """Insert the record of a PDF that ``practitioner`` uploaded, and return its public ID.

    By default the malware scan found it clean and it is not attached: it belongs to no record
    yet, so its uploader can send it with an application.
    """

    async def _insert_document() -> str:
        public_id = uuid4()
        fields = {
            'public_id': public_id,
            'kind': 'nccpa_certificate',
            'file_name': 'nccpa.pdf',
            'content_type': 'application/pdf',
            'size_bytes': 1000,
            'storage_key': f'documents/{public_id}',
            'scan_status': ScanStatus.CLEAN,
            'created_by': practitioner.user_id,
            **overrides,
        }
        session.add(Document(**fields))
        await session.flush()
        return str(public_id)

    return run_on_app_event_loop(client, _insert_document)


def _set_state_is_live(
    client: TestClient, session: AsyncSession, state_code: str, *, is_live: bool
) -> None:
    """Set whether the state is live, which is whether it accepts applications."""

    async def _update_state_row() -> None:
        await session.execute(
            update(State).where(col(State.code) == state_code).values(is_live=is_live)
        )

    run_on_app_event_loop(client, _update_state_row)


def test_starting_an_application_returns_a_new_draft(client, pa_auth_header, pa):
    email, _ = pa

    application = _start_application(client, pa_auth_header, email, 'KS')

    del application['id']  # A random UUID.
    assert application == {
        'kind': 'initial',
        'status': 'draft',
        'qualifying_license_state_code': 'KS',
        'claimed_license_number': None,
        'claimed_license_expires_on': None,
        'opened_at': None,
        'request_note': None,
        'response_note': None,
        'response_document': None,
        'requested_at': None,
        'resubmit_by': None,
        'withdrawn_at': None,
        'sworn_at': None,
        'attestations': [],
        'documents': [],
    }


def test_starting_an_application_writes_no_history_row(
    client, pa_auth_header, route_db_session, pa
):
    """History starts when the state receives the application, not while it is a draft."""
    email, _ = pa

    application = _start_application(client, pa_auth_header, email, 'KS')

    assert _fetch_application_history(client, route_db_session, application['id']) == []


def test_starting_an_application_emits_no_event(client, pa_auth_header, route_db_session, pa):
    """Events start when the state receives the application, not while it is a draft."""
    email, _ = pa

    application = _start_application(client, pa_auth_header, email, 'KS')

    assert _fetch_application_event_types(client, route_db_session, application['id']) == []


def test_starting_a_second_application_while_one_is_open_returns_409(client, pa_auth_header, pa):
    email, _ = pa
    _start_application(client, pa_auth_header, email, 'KS')

    response = client.post(
        _APPLICATIONS_ENDPOINT_PREFIX,
        json={'qualifying_license_state_code': 'OK'},
        headers=pa_auth_header(email),
    )

    assert (response.status_code, response.json()) == (
        409,
        {'code': 'APPLICATION_OPEN', 'details': ['Continue the application you already started']},
    )


def test_starting_an_application_for_a_state_that_is_not_live_returns_409(
    client, pa_auth_header, route_db_session, pa
):
    email, _ = pa
    _set_state_is_live(client, route_db_session, 'TX', is_live=False)

    response = client.post(
        _APPLICATIONS_ENDPOINT_PREFIX,
        json={'qualifying_license_state_code': 'TX'},
        headers=pa_auth_header(email),
    )

    assert (response.status_code, response.json()) == (
        409,
        {'code': 'STATE_NOT_LIVE', 'details': ['TX is not accepting applications']},
    )


def test_starting_an_application_when_already_eligible_returns_409(
    client, pa_auth_header, route_db_session, pa
):
    email, practitioner = pa
    run_on_app_event_loop(client, lambda: make_eligible_application(route_db_session, practitioner))

    response = client.post(
        _APPLICATIONS_ENDPOINT_PREFIX,
        json={'qualifying_license_state_code': 'OK'},
        headers=pa_auth_header(email),
    )

    assert (response.status_code, response.json()) == (
        409,
        {'code': 'ALREADY_ELIGIBLE', 'details': ['Contact PA Compact to change your state']},
    )


def test_listing_applications_without_a_practitioner_record_returns_404(
    client, pa_auth_header, route_db_session
):
    user_without_practitioner = run_on_app_event_loop(
        client, lambda: make_user(route_db_session, role='licensee')
    )

    response = client.get(
        _APPLICATIONS_ENDPOINT_PREFIX, headers=pa_auth_header(user_without_practitioner.email)
    )

    assert (response.status_code, response.json()) == (
        404,
        {'code': 'NOT_FOUND', 'details': ['You have no practitioner record']},
    )


def test_listing_applications_leaves_out_those_of_another_pa(
    client, pa_auth_header, route_db_session, pa
):
    email, _ = pa

    async def _insert_application_of_another_pa() -> None:
        await make_application(route_db_session, await make_practitioner(route_db_session))

    run_on_app_event_loop(client, _insert_application_of_another_pa)
    own_application = _start_application(client, pa_auth_header, email, 'KS')

    response = client.get(_APPLICATIONS_ENDPOINT_PREFIX, headers=pa_auth_header(email))

    assert response.json()['data'] == [own_application]


def test_listing_applications_returns_the_newest_first(
    client, pa_auth_header, route_db_session, pa
):
    email, practitioner = pa
    withdrawn_in_january = run_on_app_event_loop(
        client,
        lambda: make_application(
            route_db_session,
            practitioner,
            status='withdrawn',
            opened_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            withdrawn_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
            created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        ),
    )
    started_now = _start_application(client, pa_auth_header, email, 'OK')

    response = client.get(_APPLICATIONS_ENDPOINT_PREFIX, headers=pa_auth_header(email))

    withdrawn_in_january_as_read = _read_application(
        client, pa_auth_header, email, str(withdrawn_in_january.public_id)
    )
    assert response.json()['data'] == [started_now, withdrawn_in_january_as_read]


def test_reading_an_application_of_another_pa_returns_404(
    client, pa_auth_header, route_db_session, pa
):
    owner_email, _ = pa
    application = _start_application(client, pa_auth_header, owner_email, 'KS')

    async def _insert_another_pa() -> str:
        another_pa = await make_practitioner(route_db_session)
        return (await route_db_session.get(User, another_pa.user_id)).email

    another_pa_email = run_on_app_event_loop(client, _insert_another_pa)

    refused = client.get(
        _build_application_url(application['id']), headers=pa_auth_header(another_pa_email)
    )
    allowed = client.get(
        _build_application_url(application['id']), headers=pa_auth_header(owner_email)
    )

    assert (refused.status_code, refused.json()) == (
        404,
        {'code': 'NOT_FOUND', 'details': ['No such application']},
    )
    assert (allowed.status_code, allowed.json()) == (200, {'data': application})


def test_saved_license_fields_are_returned_when_the_application_is_read_again(
    client, pa_auth_header, pa
):
    email, _ = pa
    application = _start_application(client, pa_auth_header, email, 'KS')
    license_fields = {
        'claimed_license_number': 'PA-12345',
        'claimed_license_expires_on': '2027-12-31',
    }

    client.patch(
        _build_application_url(application['id']),
        json=license_fields,
        headers=pa_auth_header(email),
    )

    assert _read_application(client, pa_auth_header, email, application['id']) == (
        application | license_fields
    )


def test_saving_a_license_number_removes_the_spaces_around_it(client, pa_auth_header, pa):
    email, _ = pa
    application = _start_application(client, pa_auth_header, email, 'KS')

    response = client.patch(
        _build_application_url(application['id']),
        json={'claimed_license_number': ' PA-12345 '},
        headers=pa_auth_header(email),
    )

    assert response.json()['data'] == application | {'claimed_license_number': 'PA-12345'}


def test_saving_another_live_state_on_a_draft_changes_its_state(client, pa_auth_header, pa):
    email, _ = pa
    application = _start_application(client, pa_auth_header, email, 'KS')

    response = client.patch(
        _build_application_url(application['id']),
        json={'qualifying_license_state_code': 'OK'},
        headers=pa_auth_header(email),
    )

    assert response.json()['data'] == application | {'qualifying_license_state_code': 'OK'}


def test_changing_the_state_of_an_application_the_state_has_received_returns_409(
    client, pa_auth_header, route_db_session, pa
):
    """Once Kansas has the application, the PA cannot move it to Oklahoma, even while Kansas waits on information and other fields can change."""
    email, _ = pa
    application = _start_application(client, pa_auth_header, email, 'KS')
    _set_application_fields(
        client,
        route_db_session,
        application['id'],
        status='info_requested',
        opened_at=datetime.now(timezone.utc),
    )

    response = client.patch(
        _build_application_url(application['id']),
        json={'qualifying_license_state_code': 'OK'},
        headers=pa_auth_header(email),
    )

    assert (response.status_code, response.json()) == (
        409,
        {
            'code': 'INVALID_TRANSITION',
            'details': [
                'The state cannot change once the state of qualifying license has the application'
            ],
        },
    )


def test_saving_a_license_number_while_information_is_requested_changes_it(
    client, pa_auth_header, route_db_session, pa
):
    email, _ = pa
    application = _start_application(client, pa_auth_header, email, 'KS')
    _set_application_fields(
        client,
        route_db_session,
        application['id'],
        status='info_requested',
        opened_at=datetime.now(timezone.utc),
    )
    waiting_on_information = _read_application(client, pa_auth_header, email, application['id'])

    response = client.patch(
        _build_application_url(application['id']),
        json={'claimed_license_number': 'PA-9'},
        headers=pa_auth_header(email),
    )

    assert (response.status_code, response.json()) == (
        200,
        {'data': waiting_on_information | {'claimed_license_number': 'PA-9'}},
    )


def test_saving_a_submitted_application_returns_409(client, pa_auth_header, route_db_session, pa):
    email, _ = pa
    application = _start_application(client, pa_auth_header, email, 'KS')
    _set_application_fields(
        client,
        route_db_session,
        application['id'],
        status='submitted',
        opened_at=datetime.now(timezone.utc),
    )

    response = client.patch(
        _build_application_url(application['id']),
        json={'claimed_license_number': 'PA-9'},
        headers=pa_auth_header(email),
    )

    assert (response.status_code, response.json()) == (
        409,
        {
            'code': 'INVALID_TRANSITION',
            'details': ['An application that is submitted cannot be changed'],
        },
    )


def test_accepting_an_attestation_returns_the_application_with_it_listed(
    client, pa_auth_header, pa
):
    email, _ = pa
    application = _start_application(client, pa_auth_header, email, 'KS')

    response = client.post(
        f'{_build_application_url(application["id"])}/attestations',
        json={'code': 'service_of_process', 'version': 1},
        headers=pa_auth_header(email),
    )

    assert response.status_code == 201
    [accepted] = response.json()['data']['attestations']
    del accepted['accepted_at']  # The time of the request.
    assert accepted == {'code': 'service_of_process', 'version': 1}


def test_an_attestation_accepted_twice_is_shown_with_its_later_acceptance_time(
    client, pa_auth_header, route_db_session, pa
):
    email, _ = pa
    application = _start_application(client, pa_auth_header, email, 'KS')
    response = client.post(
        f'{_build_application_url(application["id"])}/attestations',
        json={'code': 'service_of_process', 'version': 1},
        headers=pa_auth_header(email),
    )
    later_acceptance = response.json()['data']['attestations']

    async def _store_an_earlier_acceptance_of_the_same_version() -> None:
        stored = await _fetch_application(route_db_session, application['id'])
        # Stored after the later acceptance, so only the order the route asks for can put the
        # later one last.
        route_db_session.add(
            ParticipationApplicationAttestation(
                participation_application_id=stored.id,  # type: ignore[arg-type]  # a stored application has an id
                attestation_code='service_of_process',
                attestation_version=1,
                accepted_at=datetime(2020, 1, 1, tzinfo=timezone.utc),
                created_by=stored.created_by,
            )
        )
        await route_db_session.commit()

    run_on_app_event_loop(client, _store_an_earlier_acceptance_of_the_same_version)

    shown = _read_application(client, pa_auth_header, email, application['id'])

    assert shown['attestations'] == later_acceptance


def test_accepting_a_version_that_has_been_replaced_returns_409(
    client, pa_auth_header, route_db_session, pa
):
    email, _ = pa
    application = _start_application(client, pa_auth_header, email, 'KS')

    async def _add_version_2_of_service_of_process() -> None:
        original = await route_db_session.get(Attestation, ('service_of_process', 1))
        route_db_session.add(
            Attestation(
                **original.model_dump(include={'code', 'applies_to', 'sort_order'}),
                version=2,
                text='Reworded',
                created_by=await get_system_user_id(route_db_session),
            )
        )
        await route_db_session.flush()

    run_on_app_event_loop(client, _add_version_2_of_service_of_process)

    response = client.post(
        f'{_build_application_url(application["id"])}/attestations',
        json={'code': 'service_of_process', 'version': 1},
        headers=pa_auth_header(email),
    )

    assert (response.status_code, response.json()) == (
        409,
        {'code': 'ATTESTATIONS_OUT_OF_DATE', 'details': ['service_of_process']},
    )


@pytest.mark.parametrize(
    'attestation',
    [
        pytest.param({'code': 'no_such_thing', 'version': 1}, id='unknown_code'),
        pytest.param({'code': 'truthfulness', 'version': 2}, id='unknown_version'),
    ],
)
def test_accepting_an_attestation_that_does_not_exist_returns_404(
    client, pa_auth_header, pa, attestation
):
    email, _ = pa
    application = _start_application(client, pa_auth_header, email, 'KS')

    response = client.post(
        f'{_build_application_url(application["id"])}/attestations',
        json=attestation,
        headers=pa_auth_header(email),
    )

    assert (response.status_code, response.json()) == (
        404,
        {'code': 'NOT_FOUND', 'details': ['No such attestation']},
    )


def test_accepting_an_attestation_for_privilege_requests_returns_404(client, pa_auth_header, pa):
    email, _ = pa
    application = _start_application(client, pa_auth_header, email, 'KS')

    # supervision_compliance is an attestation for privilege requests, not for this application.
    response = client.post(
        f'{_build_application_url(application["id"])}/attestations',
        json={'code': 'supervision_compliance', 'version': 1},
        headers=pa_auth_header(email),
    )

    assert (response.status_code, response.json()) == (
        404,
        {'code': 'NOT_FOUND', 'details': ['No such attestation']},
    )


def test_accepting_an_attestation_on_a_submitted_application_returns_409(
    client, pa_auth_header, route_db_session, pa
):
    email, _ = pa
    application = _start_application(client, pa_auth_header, email, 'KS')
    _set_application_fields(
        client,
        route_db_session,
        application['id'],
        status='submitted',
        opened_at=datetime.now(timezone.utc),
    )

    response = client.post(
        f'{_build_application_url(application["id"])}/attestations',
        json={'code': 'service_of_process', 'version': 1},
        headers=pa_auth_header(email),
    )

    assert (response.status_code, response.json()) == (
        409,
        {
            'code': 'INVALID_TRANSITION',
            'details': ['An application that is submitted cannot be changed'],
        },
    )


def test_submitting_a_draft_returns_it_submitted_opened_and_sworn(client, pa_auth_header, pa):
    email, _ = pa
    application = _start_application_with_accepted_attestations(client, pa_auth_header, email)
    draft = _read_application(client, pa_auth_header, email, application['id'])

    response = _submit_application(client, pa_auth_header, email, application['id'])

    submitted = response.json()['data']
    assert response.status_code == 200
    assert submitted['opened_at'] is not None
    # Only these three fields change, and the application is sworn at the moment it is opened.
    assert submitted == draft | {
        'status': 'submitted',
        'opened_at': submitted['opened_at'],
        'sworn_at': submitted['opened_at'],
    }


def test_submitting_attaches_the_uploads_it_names_to_the_application(
    client, pa_auth_header, route_db_session, pa
):
    email, practitioner = pa
    application = _start_application_with_accepted_attestations(client, pa_auth_header, email)
    document_id = _insert_document_uploaded_by(client, route_db_session, practitioner)

    response = _submit_application(
        client, pa_auth_header, email, application['id'], document_ids=[document_id]
    )

    assert response.status_code == 200
    assert [d['id'] for d in response.json()['data']['documents']] == [document_id]


def test_submitting_stores_the_sworn_name_without_the_spaces_around_it(
    client, pa_auth_header, route_db_session, pa
):
    email, _ = pa
    application = _start_application_with_accepted_attestations(client, pa_auth_header, email)

    _submit_application(
        client, pa_auth_header, email, application['id'], sworn_name='  Pat Assistant '
    )

    stored = run_on_app_event_loop(
        client, lambda: _fetch_application(route_db_session, application['id'])
    )
    assert stored.sworn_name == 'Pat Assistant'


def test_submitting_a_draft_emits_a_submitted_event(client, pa_auth_header, route_db_session, pa):
    email, _ = pa
    application = _start_application_with_accepted_attestations(client, pa_auth_header, email)

    _submit_application(client, pa_auth_header, email, application['id'])

    assert _fetch_application_event_types(client, route_db_session, application['id']) == [
        EventType.APPLICATION_SUBMITTED
    ]


def test_submitting_a_draft_writes_its_first_history_row(
    client, pa_auth_header, route_db_session, pa
):
    email, _ = pa
    application = _start_application_with_accepted_attestations(client, pa_auth_header, email)

    _submit_application(client, pa_auth_header, email, application['id'])

    [first_row] = _fetch_application_history(client, route_db_session, application['id'])
    # The row has no earlier version, and holds the application as it was sent.
    assert (
        first_row.previous,
        _get_updated_fields(first_row)['status'],
        _get_updated_fields(first_row)['qualifying_license_state_code'],
    ) == (None, 'submitted', 'KS')


def test_submitting_with_attestations_not_accepted_returns_409_and_stays_a_draft(
    client, pa_auth_header, route_db_session, pa
):
    email, _ = pa
    application = _start_application(client, pa_auth_header, email, 'KS')
    client.post(
        f'{_build_application_url(application["id"])}/attestations',
        json={'code': 'service_of_process', 'version': 1},
        headers=pa_auth_header(email),
    )

    response = _submit_application(client, pa_auth_header, email, application['id'])

    # The details list the attestations still to accept: every one but service_of_process.
    assert (response.status_code, response.json()) == (
        409,
        {
            'code': 'ATTESTATIONS_OUT_OF_DATE',
            'details': ['no_pending_investigation', 'background_check', 'truthfulness'],
        },
    )
    assert _fetch_application_status(client, route_db_session, application['id']) == 'draft'


def test_submitting_to_a_state_that_is_no_longer_live_returns_409(
    client, pa_auth_header, route_db_session, pa
):
    email, _ = pa
    application = _start_application_with_accepted_attestations(client, pa_auth_header, email)

    _set_state_is_live(client, route_db_session, 'KS', is_live=False)

    response = _submit_application(client, pa_auth_header, email, application['id'])

    assert (response.status_code, response.json()) == (
        409,
        {'code': 'STATE_NOT_LIVE', 'details': ['KS is not accepting applications']},
    )


# A PA may send only their own uploads that are not attached. A document is attached once it
# belongs to a record, such as an application or a practitioner; until then it belongs to none.
# The cases are the documents submit refuses, each sent beside one it would accept.
@pytest.mark.parametrize(
    'refused_document',
    ['someone_else', 'mine_but_attached', 'mine_but_marked_as_uploaded_by_state_staff'],
)
def test_submitting_with_a_document_that_is_not_the_pas_own_unattached_upload_returns_404(
    client, pa_auth_header, route_db_session, pa, refused_document
):
    email, practitioner = pa
    application = _start_application_with_accepted_attestations(client, pa_auth_header, email)
    mine_and_unattached = _insert_document_uploaded_by(client, route_db_session, practitioner)
    if refused_document == 'someone_else':
        another_pa = run_on_app_event_loop(client, lambda: make_practitioner(route_db_session))
        refused_id = _insert_document_uploaded_by(client, route_db_session, another_pa)
    elif refused_document == 'mine_but_attached':
        refused_id = _insert_document_uploaded_by(
            client,
            route_db_session,
            practitioner,
            owner_type=DocumentOwnerType.PRACTITIONER,
            owner_id=practitioner.id,
        )
    else:
        # Marked as an upload by Kansas staff, which only Kansas staff may see until it is attached.
        refused_id = _insert_document_uploaded_by(
            client, route_db_session, practitioner, uploaded_in_state='KS'
        )

    response = _submit_application(
        client,
        pa_auth_header,
        email,
        application['id'],
        document_ids=[mine_and_unattached, refused_id],
    )

    assert (response.status_code, response.json()) == (
        404,
        {'code': 'NOT_FOUND', 'details': ['No such document']},
    )
    assert _fetch_application_status(client, route_db_session, application['id']) == 'draft'


@pytest.mark.parametrize('scan_status', [ScanStatus.PENDING, ScanStatus.INFECTED, ScanStatus.ERROR])
def test_submitting_with_an_upload_whose_malware_scan_is_not_clean_returns_409_and_stays_a_draft(
    client, pa_auth_header, route_db_session, pa, scan_status
):
    email, practitioner = pa
    application = _start_application_with_accepted_attestations(client, pa_auth_header, email)
    document_id = _insert_document_uploaded_by(
        client, route_db_session, practitioner, file_name='nccpa.pdf', scan_status=scan_status
    )

    response = _submit_application(
        client, pa_auth_header, email, application['id'], document_ids=[document_id]
    )

    assert (response.status_code, response.json()) == (
        409,
        {'code': 'DOCUMENT_NOT_CLEAN', 'details': ['nccpa.pdf']},
    )
    assert _fetch_application_status(client, route_db_session, application['id']) == 'draft'


@pytest.mark.parametrize(
    ('body', 'problem'),
    [
        pytest.param(
            {'sworn': False, 'sworn_name': 'Pat'},
            'body.sworn: Input should be True',
            id='sworn_is_false',
        ),
        pytest.param({'sworn_name': 'Pat'}, 'body.sworn: Field required', id='sworn_left_out'),
    ],
)
def test_submitting_without_swearing_returns_422(client, pa_auth_header, pa, body, problem):
    email, _ = pa
    application = _start_application_with_accepted_attestations(client, pa_auth_header, email)

    response = client.post(
        f'{_build_application_url(application["id"])}/submit',
        json=body,
        headers=pa_auth_header(email),
    )

    assert (response.status_code, response.json()) == (
        422,
        {'code': 'VALIDATION_ERROR', 'details': [problem]},
    )


def test_submitting_with_a_blank_sworn_name_returns_422(client, pa_auth_header, pa):
    email, _ = pa
    application = _start_application_with_accepted_attestations(client, pa_auth_header, email)

    response = client.post(
        f'{_build_application_url(application["id"])}/submit',
        json={'sworn': True, 'sworn_name': '   '},
        headers=pa_auth_header(email),
    )

    assert (response.status_code, response.json()) == (
        422,
        {
            'code': 'VALIDATION_ERROR',
            'details': ['body.sworn_name: String should have at least 1 character'],
        },
    )


def test_resubmitting_changes_only_the_status_the_sworn_time_and_the_last_day_to_resubmit(
    client, pa_auth_header, route_db_session, pa
):
    """The days the PA has to answer count from ``opened_at``, so resubmitting must not move it."""
    email, _ = pa
    application = _start_application_with_accepted_attestations(client, pa_auth_header, email)
    first_received_at = datetime(2026, 10, 1, tzinfo=timezone.utc)
    _set_application_fields(
        client,
        route_db_session,
        application['id'],
        status='info_requested',
        opened_at=first_received_at,
        request_note=_INFORMATION_REQUEST_NOTE,
    )
    waiting_on_information = _read_application(client, pa_auth_header, email, application['id'])

    response = _submit_application(client, pa_auth_header, email, application['id'])

    resubmitted = response.json()['data']
    assert resubmitted == waiting_on_information | {
        'status': 'submitted',
        'resubmit_by': None,
        'sworn_at': resubmitted['sworn_at'],  # The time of the request.
    }
    assert datetime.fromisoformat(resubmitted['opened_at']) == first_received_at


def test_resubmitting_emits_a_resubmitted_event(client, pa_auth_header, route_db_session, pa):
    email, _ = pa
    application = _start_application_with_accepted_attestations(client, pa_auth_header, email)
    _set_application_fields(
        client,
        route_db_session,
        application['id'],
        status='info_requested',
        opened_at=datetime(2026, 10, 1, tzinfo=timezone.utc),
    )

    _submit_application(client, pa_auth_header, email, application['id'])

    assert _fetch_application_event_types(client, route_db_session, application['id']) == [
        EventType.APPLICATION_RESUBMITTED
    ]


def _request_information(
    client: TestClient, session: AsyncSession, application_id: str, note: str
) -> None:
    """Move a submitted application to waiting on information the way the application code does: with a history row, an event, and ``note`` as what the state asks for."""

    async def _move_application_to_info_requested() -> None:
        application = await _fetch_application(session, application_id)
        ctx = ChangeContext(await get_system_user_id(session), 'req-ask')
        await move_application_to_status(
            session,
            ctx,
            application,
            ApplicationStatus.INFO_REQUESTED,
            EventType.APPLICATION_INFO_REQUESTED,
            request_note=note,
        )
        await session.commit()

    run_on_app_event_loop(client, _move_application_to_info_requested)


def _request_information_dated_earlier(
    client: TestClient,
    session: AsyncSession,
    application_id: str,
    note: str,
    took_effect_at: datetime,
) -> None:
    """Do what ``_request_information`` does, but record the request now as having taken effect at ``took_effect_at``, as the demo seed writes it."""

    async def _write_information_request_with_effective_date() -> None:
        application = await _fetch_application(session, application_id)
        ctx = ChangeContext(await get_system_user_id(session), 'req-ask')
        before = history.snapshot_entity(application)
        application.status = ApplicationStatus.INFO_REQUESTED
        application.request_note = note
        await history.write_history(
            session, ctx, application, before=before, effective_at=took_effect_at
        )
        await emit_event(session, ctx, EventType.APPLICATION_INFO_REQUESTED, application)
        await session.commit()

    run_on_app_event_loop(client, _write_information_request_with_effective_date)


def _submit_application_then_request_information(
    client: TestClient, pa_auth_header: AuthHeaderBuilder, session: AsyncSession, email: str
) -> dict:
    """Start and submit a Kansas application, then have the state ask for ``_INFORMATION_REQUEST_NOTE``. Return the draft as it was when started."""
    application = _start_application_with_accepted_attestations(client, pa_auth_header, email)
    response = _submit_application(client, pa_auth_header, email, application['id'])
    assert response.status_code == 200, response.json()
    _request_information(client, session, application['id'], _INFORMATION_REQUEST_NOTE)
    return application


def test_an_application_waiting_on_information_shows_when_the_state_asked(
    client, pa_auth_header, route_db_session, pa
):
    email, _ = pa
    before_the_request = datetime.now(timezone.utc)
    application = _submit_application_then_request_information(
        client, pa_auth_header, route_db_session, email
    )

    shown = _read_application(client, pa_auth_header, email, application['id'])

    assert (
        before_the_request
        <= datetime.fromisoformat(shown['requested_at'])
        <= datetime.now(timezone.utc)
    )


def test_an_application_waiting_on_information_shows_the_last_day_to_resubmit(
    client, pa_auth_header, route_db_session, pa
):
    email, _ = pa
    application = _submit_application_then_request_information(
        client, pa_auth_header, route_db_session, email
    )
    _set_application_fields(
        client,
        route_db_session,
        application['id'],
        opened_at=datetime(2026, 10, 14, 15, tzinfo=timezone.utc),
    )

    shown = _read_application(client, pa_auth_header, email, application['id'])

    # 60 days from Oct 14, the day the state received the application (Rule 3 §3.7(a)(1)).
    assert shown['resubmit_by'] == '2026-12-13'


def test_requested_at_is_when_the_request_took_effect_not_when_it_was_recorded(
    client, pa_auth_header, route_db_session, pa
):
    email, _ = pa
    application = _start_application_with_accepted_attestations(client, pa_auth_header, email)
    _submit_application(client, pa_auth_header, email, application['id'])
    took_effect_at = datetime(2026, 10, 27, 15, tzinfo=timezone.utc)
    _request_information_dated_earlier(
        client, route_db_session, application['id'], _INFORMATION_REQUEST_NOTE, took_effect_at
    )

    shown = _read_application(client, pa_auth_header, email, application['id'])

    # The dashboard dates the step the same way.
    assert datetime.fromisoformat(shown['requested_at']) == took_effect_at


def test_attestations_accepted_before_a_request_dated_earlier_was_recorded_are_not_listed_and_resubmitting_returns_409(
    client, pa_auth_header, route_db_session, pa
):
    """The PA accepted after the date the request took effect but before it was recorded, so must accept again."""
    email, _ = pa
    application = _start_application_with_accepted_attestations(client, pa_auth_header, email)
    _submit_application(client, pa_auth_header, email, application['id'])
    _request_information_dated_earlier(
        client,
        route_db_session,
        application['id'],
        _INFORMATION_REQUEST_NOTE,
        took_effect_at=datetime(2026, 10, 27, 15, tzinfo=timezone.utc),
    )

    shown = _read_application(client, pa_auth_header, email, application['id'])
    refused = _submit_application(client, pa_auth_header, email, application['id'])

    assert shown['attestations'] == []
    assert (refused.status_code, refused.json()) == (
        409,
        {'code': 'ATTESTATIONS_OUT_OF_DATE', 'details': _PARTICIPATION_ATTESTATION_CODES},
    )


def test_resubmitting_without_accepting_the_attestations_again_returns_409(
    client, pa_auth_header, route_db_session, pa
):
    email, _ = pa
    application = _submit_application_then_request_information(
        client, pa_auth_header, route_db_session, email
    )

    response = _submit_application(client, pa_auth_header, email, application['id'])

    assert (response.status_code, response.json()) == (
        409,
        {'code': 'ATTESTATIONS_OUT_OF_DATE', 'details': _PARTICIPATION_ATTESTATION_CODES},
    )


def test_resubmitting_after_accepting_the_attestations_again_returns_it_submitted(
    client, pa_auth_header, route_db_session, pa
):
    email, _ = pa
    application = _submit_application_then_request_information(
        client, pa_auth_header, route_db_session, email
    )
    _accept_all_attestations(client, pa_auth_header, email, application['id'])
    waiting_on_information = _read_application(client, pa_auth_header, email, application['id'])

    response = _submit_application(client, pa_auth_header, email, application['id'])

    resubmitted = response.json()['data']
    assert response.status_code == 200
    assert resubmitted == waiting_on_information | {
        'status': 'submitted',
        'requested_at': None,
        'resubmit_by': None,
        'sworn_at': resubmitted['sworn_at'],  # The time of the request.
    }


def test_each_attestation_is_stored_once_to_submit_and_once_to_resubmit(
    client, pa_auth_header, route_db_session, pa
):
    email, _ = pa
    application = _submit_application_then_request_information(
        client, pa_auth_header, route_db_session, email
    )

    # Accepting twice in a row adds nothing the second time.
    _accept_all_attestations(client, pa_auth_header, email, application['id'])
    _accept_all_attestations(client, pa_auth_header, email, application['id'])

    async def _count_acceptances() -> int:
        stored = await _fetch_application(route_db_session, application['id'])
        statement = select(ParticipationApplicationAttestation).where(
            col(ParticipationApplicationAttestation.participation_application_id) == stored.id
        )
        return len((await route_db_session.scalars(statement)).all())

    # Four attestations, each accepted once before submitting and once after the request.
    assert run_on_app_event_loop(client, _count_acceptances) == 8


def test_saving_a_blank_reply_to_a_request_stores_no_reply(
    client, pa_auth_header, route_db_session, pa
):
    email, _ = pa
    application = _submit_application_then_request_information(
        client, pa_auth_header, route_db_session, email
    )

    waiting_on_information = _read_application(client, pa_auth_header, email, application['id'])

    response = client.patch(
        _build_application_url(application['id']),
        json={'response_note': '  '},
        headers=pa_auth_header(email),
    )

    assert (response.status_code, response.json()) == (
        200,
        {'data': waiting_on_information | {'response_note': None}},
    )


def test_saving_a_reply_to_a_request_removes_the_spaces_around_it(
    client, pa_auth_header, route_db_session, pa
):
    email, _ = pa
    application = _submit_application_then_request_information(
        client, pa_auth_header, route_db_session, email
    )

    waiting_on_information = _read_application(client, pa_auth_header, email, application['id'])

    response = client.patch(
        _build_application_url(application['id']),
        json={'response_note': ' Attached my certificate. '},
        headers=pa_auth_header(email),
    )

    assert (response.status_code, response.json()) == (
        200,
        {'data': waiting_on_information | {'response_note': 'Attached my certificate.'}},
    )


def test_resubmitting_writes_the_reply_to_history(client, pa_auth_header, route_db_session, pa):
    email, _ = pa
    application = _submit_application_then_request_information(
        client, pa_auth_header, route_db_session, email
    )
    client.patch(
        _build_application_url(application['id']),
        json={'response_note': 'Attached my certificate.'},
        headers=pa_auth_header(email),
    )
    _accept_all_attestations(client, pa_auth_header, email, application['id'])

    _submit_application(client, pa_auth_header, email, application['id'])

    latest_row = _fetch_application_history(client, route_db_session, application['id'])[-1]
    assert _get_updated_fields(latest_row)['response_note'] == 'Attached my certificate.'


def test_a_second_request_for_information_clears_the_reply_to_the_first(
    client, pa_auth_header, route_db_session, pa
):
    email, _ = pa
    application = _submit_application_then_request_information(
        client, pa_auth_header, route_db_session, email
    )
    client.patch(
        _build_application_url(application['id']),
        json={'response_note': 'Attached my certificate.'},
        headers=pa_auth_header(email),
    )
    _accept_all_attestations(client, pa_auth_header, email, application['id'])
    _submit_application(client, pa_auth_header, email, application['id'])

    _request_information(client, route_db_session, application['id'], 'Sign page 2.')

    shown = _read_application(client, pa_auth_header, email, application['id'])
    assert (shown['request_note'], shown['response_note']) == ('Sign page 2.', None)
    latest_row = _fetch_application_history(client, route_db_session, application['id'])[-1]
    assert latest_row.removed == {'response_note': 'Attached my certificate.'}


def _make_application_ready_to_resubmit(
    client: TestClient, pa_auth_header: AuthHeaderBuilder, session: AsyncSession, email: str
) -> dict:
    """Start and submit a Kansas application, have the state ask for information, and accept every attestation again, so that only the uploads decide whether a resubmission is taken. Return the draft as it was when started."""
    application = _submit_application_then_request_information(
        client, pa_auth_header, session, email
    )
    _accept_all_attestations(client, pa_auth_header, email, application['id'])
    return application


def test_an_application_waiting_on_information_returns_the_newest_reply_upload_as_its_response_document(
    client, pa_auth_header, route_db_session, pa
):
    email, practitioner = pa
    application = _submit_application_then_request_information(
        client, pa_auth_header, route_db_session, email
    )
    _insert_document_uploaded_by(
        client,
        route_db_session,
        practitioner,
        kind='information_response',
        file_name='first-try.pdf',
        scan_status=ScanStatus.INFECTED,
    )
    newest_id = _insert_document_uploaded_by(
        client,
        route_db_session,
        practitioner,
        kind='information_response',
        file_name='certificate.pdf',
        scan_status=ScanStatus.PENDING,
    )

    response_document = _read_application(client, pa_auth_header, email, application['id'])[
        'response_document'
    ]

    del response_document['created_at']  # The time the test inserted the row.
    assert response_document == {
        'id': newest_id,
        'file_name': 'certificate.pdf',
        'content_type': 'application/pdf',
        'size_bytes': 1000,
        'kind': 'information_response',
        'scan_status': 'pending',
    }


def test_an_upload_of_another_kind_is_not_the_response_document(
    client, pa_auth_header, route_db_session, pa
):
    email, practitioner = pa
    application = _submit_application_then_request_information(
        client, pa_auth_header, route_db_session, email
    )
    # The kind of the proof a PA uploads when applying for a privilege.
    _insert_document_uploaded_by(client, route_db_session, practitioner, kind='jurisprudence_proof')

    shown = _read_application(client, pa_auth_header, email, application['id'])

    assert shown['response_document'] is None


def test_a_reply_upload_made_before_the_state_asked_is_not_the_response_document(
    client, pa_auth_header, route_db_session, pa
):
    """A file left over from an earlier request must not be offered as the reply to this one."""
    email, practitioner = pa
    _insert_document_uploaded_by(
        client, route_db_session, practitioner, kind='information_response'
    )
    application = _submit_application_then_request_information(
        client, pa_auth_header, route_db_session, email
    )

    shown = _read_application(client, pa_auth_header, email, application['id'])

    assert shown['response_document'] is None


def test_resubmitting_with_the_response_document_attaches_it_and_not_an_older_infected_upload(
    client, pa_auth_header, route_db_session, pa
):
    email, practitioner = pa
    application = _make_application_ready_to_resubmit(
        client, pa_auth_header, route_db_session, email
    )
    _insert_document_uploaded_by(
        client,
        route_db_session,
        practitioner,
        kind='information_response',
        scan_status=ScanStatus.INFECTED,
    )
    clean_and_newest_id = _insert_document_uploaded_by(
        client,
        route_db_session,
        practitioner,
        kind='information_response',
        scan_status=ScanStatus.CLEAN,
    )

    response = _submit_application(
        client, pa_auth_header, email, application['id'], document_ids=[clean_and_newest_id]
    )

    assert response.status_code == 200
    assert [d['id'] for d in response.json()['data']['documents']] == [clean_and_newest_id]


# ``error`` is what the scan records for a file that never reached storage, such as an upload
# the PA abandoned. Neither file can ever be sent, so neither may stop the PA resubmitting.
@pytest.mark.parametrize('scan_status', [ScanStatus.INFECTED, ScanStatus.ERROR])
def test_resubmitting_without_a_document_succeeds_when_the_scan_refused_the_reply_upload(
    client, pa_auth_header, route_db_session, pa, scan_status
):
    email, practitioner = pa
    application = _make_application_ready_to_resubmit(
        client, pa_auth_header, route_db_session, email
    )
    _insert_document_uploaded_by(
        client,
        route_db_session,
        practitioner,
        kind='information_response',
        scan_status=scan_status,
    )

    response = _submit_application(client, pa_auth_header, email, application['id'])

    resubmitted = response.json()['data']
    assert (response.status_code, resubmitted['status'], resubmitted['documents']) == (
        200,
        'submitted',
        [],
    )


def test_resubmitting_without_a_document_attaches_none_of_the_pa_s_clean_uploads(
    client, pa_auth_header, route_db_session, pa
):
    email, practitioner = pa
    application = _make_application_ready_to_resubmit(
        client, pa_auth_header, route_db_session, email
    )
    _insert_document_uploaded_by(
        client,
        route_db_session,
        practitioner,
        kind='information_response',
        scan_status=ScanStatus.CLEAN,
    )
    _insert_document_uploaded_by(
        client,
        route_db_session,
        practitioner,
        kind='jurisprudence_proof',
        scan_status=ScanStatus.CLEAN,
    )

    response = _submit_application(client, pa_auth_header, email, application['id'])

    assert (response.status_code, response.json()['data']['documents']) == (200, [])


# A resubmission takes only the application's response document. Each case names a clean
# upload of the PA's own that is not it.
@pytest.mark.parametrize(
    'refused_document',
    ['replaced_by_a_newer_upload', 'of_another_kind', 'uploaded_before_the_state_asked'],
)
def test_resubmitting_with_an_upload_that_is_not_the_response_document_returns_404(
    client, pa_auth_header, route_db_session, pa, refused_document
):
    email, practitioner = pa
    if refused_document == 'uploaded_before_the_state_asked':
        refused_id = _insert_document_uploaded_by(
            client, route_db_session, practitioner, kind='information_response'
        )
    application = _make_application_ready_to_resubmit(
        client, pa_auth_header, route_db_session, email
    )
    if refused_document == 'replaced_by_a_newer_upload':
        refused_id = _insert_document_uploaded_by(
            client, route_db_session, practitioner, kind='information_response'
        )
        _insert_document_uploaded_by(
            client, route_db_session, practitioner, kind='information_response'
        )
    elif refused_document == 'of_another_kind':
        refused_id = _insert_document_uploaded_by(
            client, route_db_session, practitioner, kind='jurisprudence_proof'
        )

    response = _submit_application(
        client, pa_auth_header, email, application['id'], document_ids=[refused_id]
    )

    assert (response.status_code, response.json()) == (
        404,
        {'code': 'NOT_FOUND', 'details': ['No such document']},
    )
    assert (
        _fetch_application_status(client, route_db_session, application['id']) == 'info_requested'
    )


def test_resubmitting_while_the_response_document_s_scan_is_running_returns_409(
    client, pa_auth_header, route_db_session, pa
):
    email, practitioner = pa
    application = _make_application_ready_to_resubmit(
        client, pa_auth_header, route_db_session, email
    )
    document_id = _insert_document_uploaded_by(
        client,
        route_db_session,
        practitioner,
        kind='information_response',
        file_name='certificate.pdf',
        scan_status=ScanStatus.PENDING,
    )

    response = _submit_application(
        client, pa_auth_header, email, application['id'], document_ids=[document_id]
    )

    assert (response.status_code, response.json()) == (
        409,
        {'code': 'DOCUMENT_SCAN_NOT_FINISHED', 'details': ['certificate.pdf']},
    )
    assert (
        _fetch_application_status(client, route_db_session, application['id']) == 'info_requested'
    )


@pytest.mark.parametrize('scan_status', [ScanStatus.INFECTED, ScanStatus.ERROR])
def test_resubmitting_with_a_response_document_the_scan_refused_returns_409(
    client, pa_auth_header, route_db_session, pa, scan_status
):
    email, practitioner = pa
    application = _make_application_ready_to_resubmit(
        client, pa_auth_header, route_db_session, email
    )
    document_id = _insert_document_uploaded_by(
        client,
        route_db_session,
        practitioner,
        kind='information_response',
        file_name='certificate.pdf',
        scan_status=scan_status,
    )

    response = _submit_application(
        client, pa_auth_header, email, application['id'], document_ids=[document_id]
    )

    assert (response.status_code, response.json()) == (
        409,
        {'code': 'DOCUMENT_NOT_CLEAN', 'details': ['certificate.pdf']},
    )
    assert (
        _fetch_application_status(client, route_db_session, application['id']) == 'info_requested'
    )


def test_saving_a_reply_on_a_draft_returns_409(client, pa_auth_header, pa):
    """A reply answers a request for information, and the state has made none of a draft."""
    email, _ = pa
    application = _start_application(client, pa_auth_header, email, 'KS')

    response = client.patch(
        _build_application_url(application['id']),
        json={'response_note': 'Hello.'},
        headers=pa_auth_header(email),
    )

    assert (response.status_code, response.json()) == (
        409,
        {'code': 'INVALID_TRANSITION', 'details': ['Only a request for information takes a reply']},
    )


def test_submitting_a_submitted_application_returns_409(client, pa_auth_header, pa):
    email, _ = pa
    application = _start_application_with_accepted_attestations(client, pa_auth_header, email)
    _submit_application(client, pa_auth_header, email, application['id'])

    response = _submit_application(client, pa_auth_header, email, application['id'])

    assert (response.status_code, response.json()) == (
        409,
        {
            'code': 'INVALID_TRANSITION',
            'details': ['An application that is submitted cannot be submitted'],
        },
    )


def test_withdrawing_a_submitted_application_returns_it_withdrawn(client, pa_auth_header, pa):
    email, _ = pa
    application = _start_application_with_accepted_attestations(client, pa_auth_header, email)
    submitted = _submit_application(client, pa_auth_header, email, application['id']).json()['data']

    response = client.post(
        f'{_build_application_url(application["id"])}/withdraw', headers=pa_auth_header(email)
    )

    withdrawn = response.json()['data']
    assert response.status_code == 200
    assert withdrawn['withdrawn_at'] is not None
    assert withdrawn == submitted | {
        'status': 'withdrawn',
        'withdrawn_at': withdrawn['withdrawn_at'],  # The time of the request.
    }


def test_withdrawing_emits_a_withdrawn_event(client, pa_auth_header, route_db_session, pa):
    email, _ = pa
    application = _start_application_with_accepted_attestations(client, pa_auth_header, email)
    _submit_application(client, pa_auth_header, email, application['id'])

    client.post(
        f'{_build_application_url(application["id"])}/withdraw', headers=pa_auth_header(email)
    )

    assert _fetch_application_event_types(client, route_db_session, application['id']) == [
        EventType.APPLICATION_SUBMITTED,
        EventType.APPLICATION_WITHDRAWN,
    ]


def test_withdrawing_writes_a_history_row_with_the_new_status(
    client, pa_auth_header, route_db_session, pa
):
    email, _ = pa
    application = _start_application_with_accepted_attestations(client, pa_auth_header, email)
    _submit_application(client, pa_auth_header, email, application['id'])

    client.post(
        f'{_build_application_url(application["id"])}/withdraw', headers=pa_auth_header(email)
    )

    latest_row = _fetch_application_history(client, route_db_session, application['id'])[-1]
    assert _get_updated_fields(latest_row)['status'] == 'withdrawn'


def test_withdrawing_a_draft_returns_409(client, pa_auth_header, pa):
    """A draft has not been sent to a state, so there is nothing to withdraw."""
    email, _ = pa
    application = _start_application(client, pa_auth_header, email, 'KS')

    response = client.post(
        f'{_build_application_url(application["id"])}/withdraw', headers=pa_auth_header(email)
    )

    assert (response.status_code, response.json()) == (
        409,
        {
            'code': 'INVALID_TRANSITION',
            'details': ['An application that is draft cannot become withdrawn'],
        },
    )


def test_license_expiry_rejects_nondate_string(client, pa_auth_header, pa):
    email, _ = pa
    application = _start_application(client, pa_auth_header, email, 'KS')

    response = client.patch(
        _build_application_url(application['id']),
        json={'claimed_license_expires_on': 'soon'},
        headers=pa_auth_header(email),
    )

    assert (response.status_code, response.json()) == (
        422,
        {
            'code': 'VALIDATION_ERROR',
            'details': [
                'body.claimed_license_expires_on: Input should be a valid date or datetime, input is too short'
            ],
        },
    )
