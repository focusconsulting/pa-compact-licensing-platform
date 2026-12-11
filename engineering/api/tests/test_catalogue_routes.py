"""What the application wizard reads before it writes: attestations, states, and the PA's unattached uploads."""

from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from licensing_api.repo.document import Document, DocumentOwnerType
from licensing_api.repo.practitioner import Practitioner
from licensing_api.repo.state import State
from licensing_api.repo.user import User
from tests.factories import make_practitioner


def _insert_document_uploaded_by(
    client: TestClient, session: AsyncSession, practitioner: Practitioner, **overrides: object
) -> str:
    """Insert the record of a PDF that ``practitioner`` uploaded, and return its public ID.

    By default it is not attached: it belongs to no record yet, such as an application.
    """

    async def _insert() -> str:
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

    assert client.portal is not None
    return client.portal.call(_insert)


def test_participation_attestations_are_listed_without_signing_in_in_the_order_to_show_them(client):
    # No Authorization header: the endpoint is public.
    response = client.get('/api/public/attestations', params={'applies_to': 'participation'})

    attestations = response.json()['data']
    assert response.status_code == 200
    assert [(a['code'], a['version'], a['applies_to']) for a in attestations] == [
        ('service_of_process', 1, 'participation'),
        ('no_pending_investigation', 1, 'participation'),
        ('background_check', 1, 'participation'),
        ('truthfulness', 1, 'participation'),
    ]
    assert attestations[1] == {
        'code': 'no_pending_investigation',
        'version': 1,
        'applies_to': 'participation',
        'text': 'I am not aware of any pending investigation of my license in my state of qualifying license.',
    }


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
                accepts_sql_applications=True,
                practice_requirements_url='https://ks.example/pa-practice',
            )
        )

    client.portal.call(_make_kansas_a_live_member)

    # No Authorization header: the endpoint is public.
    response = client.get('/api/public/states')

    states_by_code = {state['code']: state for state in response.json()['data']}
    assert response.status_code == 200
    assert states_by_code['KS'] == {
        'code': 'KS',
        'name': 'Kansas',
        'is_member': True,
        'is_live': True,
        'accepts_sql_applications': True,
        'practice_requirements_url': 'https://ks.example/pa-practice',
    }
    # The 50 states, the District of Columbia, and five territories.
    assert len(states_by_code) == 56


def test_a_pa_lists_only_their_own_unattached_uploads(client, auth_header, route_db_session):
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

    response = client.get('/api/me/documents/unattached', headers=auth_header(email))

    assert [document['id'] for document in response.json()['data']] == [mine_and_unattached]
