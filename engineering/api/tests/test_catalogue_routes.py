"""What the application wizard reads before it writes: attestations and states."""

from sqlalchemy import update
from sqlmodel import col

from licensing_api.repo.state import State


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
                can_be_sql=True,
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
        'practice_requirements_url': 'https://ks.example/pa-practice',
    }
    # The 50 states, the District of Columbia, and five territories.
    assert len(states_by_code) == 56
