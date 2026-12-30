"""What the application wizard reads before it writes: attestations, states, and the PA's unattached uploads."""

from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.repo.attestation import Attestation
from licensing_api.repo.document import Document, DocumentOwnerType
from licensing_api.repo.practitioner import Practitioner
from licensing_api.repo.state import State
from licensing_api.repo.user import User
from tests.factories import make_practitioner
from tests.route_helpers import run_on_app_event_loop


def _insert_document_uploaded_by(
    client: TestClient, session: AsyncSession, practitioner: Practitioner, **overrides: object
) -> str:
    """Insert the record of a PDF that ``practitioner`` uploaded, and return its public ID.

    By default it is not attached: it belongs to no record yet, such as an application.
    """

    async def _insert_document_record() -> str:
        public_id = uuid4()
        session.add(
            Document(
                **{
                    'public_id': public_id,
                    'kind': 'nccpa_certificate',
                    'file_name': 'nccpa.pdf',
                    'content_type': 'application/pdf',
                    'size_bytes': 1000,
                    'storage_key': f'documents/{public_id}',
                    'created_by': practitioner.user_id,
                    **overrides,
                }
            )
        )
        await session.flush()
        return str(public_id)

    return run_on_app_event_loop(client, _insert_document_record)


async def _fetch_attestation_text_by_code(session: AsyncSession) -> dict[str, str]:
    """Return the text of version 1 of each attestation, keyed by its code."""
    attestations = await session.scalars(select(Attestation).where(col(Attestation.version) == 1))
    return {attestation.code: attestation.text for attestation in attestations}


def test_participation_attestations_are_listed_without_signing_in_in_the_order_to_show_them(
    client, route_db_session
):
    # The migrations insert the four statements a PA accepts to apply, each with its text.
    text_by_code = run_on_app_event_loop(
        client, lambda: _fetch_attestation_text_by_code(route_db_session)
    )

    # No Authorization header: the endpoint is public.
    response = client.get('/api/public/attestations', params={'applies_to': 'participation'})

    assert response.status_code == 200
    assert response.json() == {
        'data': [
            {
                'code': code,
                'version': 1,
                'applies_to': 'participation',
                'text': text_by_code[code],
            }
            for code in (
                'service_of_process',
                'no_pending_investigation',
                'background_check',
                'truthfulness',
            )
        ]
    }
    assert text_by_code['no_pending_investigation'] == (
        'I am not aware of any pending investigation of my license in my state of qualifying license.'
    )


def test_listing_attestations_for_an_unknown_applies_to_value_returns_422(client):
    response = client.get('/api/public/attestations', params={'applies_to': 'renewal'})

    assert (response.status_code, response.json()) == (
        422,
        {
            'code': 'VALIDATION_ERROR',
            'details': ["query.applies_to: Input should be 'participation' or 'privilege'"],
        },
    )


def test_states_are_listed_without_signing_in_with_whether_each_is_a_live_member(
    client, route_db_session
):
    async def _make_kansas_a_live_member() -> None:
        await route_db_session.execute(
            update(State)
            .where(col(State.code) == 'KS')
            .values(
                is_member=True,
                is_live=True,
                can_be_sql=True,
                practice_requirements_url='https://ks.example/pa-practice',
            )
        )

    run_on_app_event_loop(client, _make_kansas_a_live_member)

    # No Authorization header: the endpoint is public.
    response = client.get('/api/public/states')

    states_by_code = {state['code']: state for state in response.json()['data']}
    assert response.status_code == 200
    assert states_by_code['KS'] == {
        'code': 'KS',
        'name': 'Kansas',
        'is_member': True,
        'is_live': True,
        'practice_requirements_url': 'https://ks.example/pa-practice',
    }
    # The 50 states, the District of Columbia, and five territories.
    assert len(states_by_code) == 56


def test_a_pa_lists_only_their_own_unattached_uploads(client, pa_auth_header, route_db_session):
    practitioner = client.portal.call(lambda: make_practitioner(route_db_session))
    email = client.portal.call(lambda: route_db_session.get(User, practitioner.user_id)).email
    mine_and_unattached = _insert_document_uploaded_by(client, route_db_session, practitioner)
    # Attached: it already belongs to a record, here the PA's practitioner record.
    _insert_document_uploaded_by(
        client,
        route_db_session,
        practitioner,
        owner_type=DocumentOwnerType.PRACTITIONER,
        owner_id=practitioner.id,
    )
    # Marked as an upload by Kansas staff, which only Kansas staff may see until it is attached.
    _insert_document_uploaded_by(client, route_db_session, practitioner, uploaded_in_state='KS')
    another_pa = client.portal.call(lambda: make_practitioner(route_db_session))
    _insert_document_uploaded_by(client, route_db_session, another_pa)

    response = client.get('/api/me/documents/unattached', headers=pa_auth_header(email))

    assert [document['id'] for document in response.json()['data']] == [mine_and_unattached]
