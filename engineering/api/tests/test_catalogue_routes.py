"""What the application wizard reads before it writes: attestations and states."""

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.repo.attestation import Attestation
from licensing_api.repo.state import State
from tests.route_helpers import run_on_app_event_loop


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
                can_be_qualifying_license_state=True,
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
