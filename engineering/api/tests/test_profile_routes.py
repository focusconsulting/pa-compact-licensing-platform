"""The PA's own profile: what the application's first step reads and saves."""

from datetime import date, datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.repo.domain_event import EventType
from licensing_api.repo.history import PractitionerHistory, PractitionerOtherNameHistory
from licensing_api.repo.practitioner import Practitioner, PractitionerOtherName
from tests.factories import make_user
from tests.route_helpers import (
    fetch_event_types_about_records_on_app_event_loop,
    make_pa_with_sign_in_email_on_app_event_loop,
    run_on_app_event_loop,
)

_PROFILE_ENDPOINT = '/api/me/profile'
_KANSAS_RESIDENCE = {
    'line1': '100 Sample Street',
    'city': 'Sample City',
    'region': 'KS',
    'postal_code': '66601',
    'country_code': 'US',
}
_VERIFIED_AT = datetime(2026, 10, 20, tzinfo=timezone.utc)
_EMPTY_PROFILE_FIELDS = {
    'legal_first_name': None,
    'legal_last_name': None,
    'date_of_birth': None,
    'residence': None,
    'nccpa_certification_number': None,
    'other_names': [],
    'verified': {},
}
# The profile fields of the PA that make_practitioner inserts when given no other values.
_PAT_ASSISTANT_PROFILE_FIELDS = {
    **_EMPTY_PROFILE_FIELDS,
    'legal_first_name': 'Pat',
    'legal_last_name': 'Assistant',
    'date_of_birth': '1990-01-01',
}
_SMITH_OTHER_NAME = {
    'first_name': None,
    'middle_name': None,
    'last_name': 'Smith',
    'name_suffix': None,
}


def _profile_response_body(**fields: object) -> dict:
    """Return the profile response for Pat Assistant; ``fields`` replace the values of ``_PAT_ASSISTANT_PROFILE_FIELDS``."""
    return {'data': {**_PAT_ASSISTANT_PROFILE_FIELDS, **fields}}


@pytest.fixture
def pa(client: TestClient, route_db_session: AsyncSession) -> tuple[str, Practitioner]:
    """Insert Pat Assistant, a PA no state has verified anything about. Return their sign-in email and practitioner record."""
    return make_pa_with_sign_in_email_on_app_event_loop(client, route_db_session)


@pytest.fixture
def verified_pa(client: TestClient, route_db_session: AsyncSession) -> tuple[str, Practitioner]:
    """Insert a PA whose date of birth, other name (Smith), and NCCPA number Kansas verified at ``_VERIFIED_AT``. Return their sign-in email and practitioner record."""
    email, practitioner = make_pa_with_sign_in_email_on_app_event_loop(
        client,
        route_db_session,
        date_of_birth=date(1988, 3, 14),
        nccpa_certification_number='1234567',
        identity_verified_by_state='KS',
        identity_verified_at=_VERIFIED_AT,
        certification_verified_by_state='KS',
        certification_verified_at=_VERIFIED_AT,
    )

    async def _insert_other_name() -> None:
        assert practitioner.id is not None
        route_db_session.add(
            PractitionerOtherName(
                practitioner_id=practitioner.id,
                last_name='Smith',
                created_by=practitioner.created_by,
            )
        )
        await route_db_session.flush()

    run_on_app_event_loop(client, _insert_other_name)
    return email, practitioner


def _fetch_practitioner(
    client: TestClient, session: AsyncSession, practitioner_id: int | None
) -> Practitioner:
    """Read the practitioner's row again from the database, discarding what the session had loaded."""

    async def _fetch_practitioner_ignoring_loaded_objects() -> Practitioner:
        session.expunge_all()
        practitioner = await session.get(Practitioner, practitioner_id)
        assert practitioner is not None
        return practitioner

    return run_on_app_event_loop(client, _fetch_practitioner_ignoring_loaded_objects)


def test_a_new_pa_s_profile_has_only_their_registered_name_and_date_of_birth(
    client, pa_auth_header, route_db_session
):
    email, _ = make_pa_with_sign_in_email_on_app_event_loop(
        client,
        route_db_session,
        legal_first_name='Jordan',
        legal_last_name='Sample',
        date_of_birth=date(1990, 1, 1),
    )

    response = client.get(_PROFILE_ENDPOINT, headers=pa_auth_header(email))

    assert response.json()['data'] == {
        'legal_first_name': 'Jordan',
        'legal_last_name': 'Sample',
        'date_of_birth': '1990-01-01',
        'residence': None,
        'nccpa_certification_number': None,
        'other_names': [],
        'verified': {},
    }


def test_saving_the_profile_returns_and_stores_the_fields_sent(
    client, pa_auth_header, route_db_session
):
    email, practitioner = make_pa_with_sign_in_email_on_app_event_loop(
        client, route_db_session, legal_first_name='Jordan', legal_last_name='Sample'
    )

    response = client.patch(
        _PROFILE_ENDPOINT,
        json={
            'date_of_birth': '1988-03-14',
            'residence': _KANSAS_RESIDENCE,
            'nccpa_certification_number': '1234567',
            'other_names': [{'first_name': 'Jordan', 'last_name': 'Smith'}],
        },
        headers=pa_auth_header(email),
    )

    saved = {
        'legal_first_name': 'Jordan',
        'legal_last_name': 'Sample',
        'date_of_birth': '1988-03-14',
        'residence': {**_KANSAS_RESIDENCE, 'line2': None},
        'nccpa_certification_number': '1234567',
        'other_names': [
            {'first_name': 'Jordan', 'middle_name': None, 'last_name': 'Smith', 'name_suffix': None}
        ],
        'verified': {},
    }
    assert (response.status_code, response.json()) == (200, {'data': saved})
    assert client.get(_PROFILE_ENDPOINT, headers=pa_auth_header(email)).json() == {'data': saved}
    stored = _fetch_practitioner(client, route_db_session, practitioner.id)
    assert stored.date_of_birth == date(1988, 3, 14)


def test_saving_an_nccpa_number_removes_the_spaces_around_it(client, pa_auth_header, pa):
    email, _ = pa

    response = client.patch(
        _PROFILE_ENDPOINT,
        json={'nccpa_certification_number': ' 1234567 '},
        headers=pa_auth_header(email),
    )

    assert (response.status_code, response.json()) == (
        200,
        _profile_response_body(nccpa_certification_number='1234567'),
    )


def test_saving_every_group_of_fields_records_the_pa_as_who_entered_each(
    client, pa_auth_header, route_db_session, pa
):
    """The practitioner record keeps its fields in three groups: identity, residence, and certification. Each has a column for the user who entered it."""
    email, practitioner = pa

    client.patch(
        _PROFILE_ENDPOINT,
        json={
            'date_of_birth': '1988-03-14',
            'residence': _KANSAS_RESIDENCE,
            'nccpa_certification_number': '1234567',
        },
        headers=pa_auth_header(email),
    )

    stored = _fetch_practitioner(client, route_db_session, practitioner.id)
    assert (
        stored.identity_entered_by,
        stored.residence_entered_by,
        stored.certification_entered_by,
    ) == (practitioner.user_id, practitioner.user_id, practitioner.user_id)


def test_saving_only_the_nccpa_number_records_the_pa_as_who_entered_only_the_certification_group(
    client, pa_auth_header, route_db_session, pa
):
    email, practitioner = pa

    client.patch(
        _PROFILE_ENDPOINT,
        json={'nccpa_certification_number': '1234567'},
        headers=pa_auth_header(email),
    )

    stored = _fetch_practitioner(client, route_db_session, practitioner.id)
    assert (
        stored.certification_entered_by,
        stored.residence_entered_by,
        stored.identity_entered_by,
    ) == (practitioner.user_id, None, None)


def test_changing_an_address_a_state_verified_succeeds_and_keeps_the_verification(
    client, pa_auth_header, route_db_session
):
    """The address stays the PA's to change after a state verifies it, because the PA reports address changes (Rule 4 §4.3(e))."""
    email, practitioner = make_pa_with_sign_in_email_on_app_event_loop(
        client,
        route_db_session,
        residence_verified_by_state='KS',
        residence_verified_at=datetime(2026, 6, 1, tzinfo=timezone.utc),
    )

    response = client.patch(
        _PROFILE_ENDPOINT, json={'residence': _KANSAS_RESIDENCE}, headers=pa_auth_header(email)
    )

    assert (response.status_code, response.json()) == (
        200,
        _profile_response_body(residence={**_KANSAS_RESIDENCE, 'line2': None}),
    )
    stored = _fetch_practitioner(client, route_db_session, practitioner.id)
    assert stored.residence_verified_by_state == 'KS'


def test_saving_a_change_emits_one_profile_changed_event(
    client, pa_auth_header, route_db_session, pa
):
    email, practitioner = pa

    client.patch(
        _PROFILE_ENDPOINT,
        json={'residence': _KANSAS_RESIDENCE, 'other_names': [{'last_name': 'Smith'}]},
        headers=pa_auth_header(email),
    )

    assert fetch_event_types_about_records_on_app_event_loop(
        client, route_db_session, practitioner
    ) == [EventType.PRACTITIONER_PROFILE_CHANGED]


def test_saving_the_same_values_a_second_time_emits_no_second_event(
    client, pa_auth_header, route_db_session, pa
):
    email, practitioner = pa
    body = {'residence': _KANSAS_RESIDENCE, 'other_names': [{'last_name': 'Smith'}]}
    client.patch(_PROFILE_ENDPOINT, json=body, headers=pa_auth_header(email))

    client.patch(_PROFILE_ENDPOINT, json=body, headers=pa_auth_header(email))

    # One event, from the first save.
    assert fetch_event_types_about_records_on_app_event_loop(
        client, route_db_session, practitioner
    ) == [EventType.PRACTITIONER_PROFILE_CHANGED]


def test_saving_other_names_replaces_the_whole_list(client, pa_auth_header, pa):
    email, _ = pa
    client.patch(
        _PROFILE_ENDPOINT,
        json={'other_names': [{'last_name': 'Smith'}]},
        headers=pa_auth_header(email),
    )

    response = client.patch(
        _PROFILE_ENDPOINT,
        json={'other_names': [{'last_name': 'Jones'}]},
        headers=pa_auth_header(email),
    )

    assert (response.status_code, response.json()) == (
        200,
        _profile_response_body(other_names=[{**_SMITH_OTHER_NAME, 'last_name': 'Jones'}]),
    )


def test_an_other_name_no_longer_listed_is_marked_removed_and_its_history_kept(
    client, pa_auth_header, route_db_session, pa
):
    email, practitioner = pa
    client.patch(
        _PROFILE_ENDPOINT,
        json={'other_names': [{'last_name': 'Smith'}]},
        headers=pa_auth_header(email),
    )

    client.patch(
        _PROFILE_ENDPOINT,
        json={'other_names': [{'last_name': 'Jones'}]},
        headers=pa_auth_header(email),
    )

    async def _fetch_other_names_and_their_history() -> tuple[
        list[PractitionerOtherName], list[PractitionerOtherNameHistory]
    ]:
        names = (
            await route_db_session.scalars(
                select(PractitionerOtherName).where(
                    col(PractitionerOtherName.practitioner_id) == practitioner.id
                )
            )
        ).all()
        history_rows = (
            await route_db_session.scalars(
                select(PractitionerOtherNameHistory).where(
                    col(PractitionerOtherNameHistory.entity_id).in_([n.id for n in names])
                )
            )
        ).all()
        return list(names), list(history_rows)

    names, history_rows = run_on_app_event_loop(client, _fetch_other_names_and_their_history)
    assert {(name.last_name, name.removed_at is not None) for name in names} == {
        ('Smith', True),
        ('Jones', False),
    }
    # One row each for adding Smith, removing Smith, and adding Jones.
    assert len(history_rows) == 3


def test_changing_only_other_names_writes_practitioner_history_and_a_profile_changed_event(
    client, pa_auth_header, route_db_session, pa
):
    """Other names are rows of their own table, so a change to them must still be recorded against the practitioner."""
    email, practitioner = pa

    client.patch(
        _PROFILE_ENDPOINT,
        json={'other_names': [{'last_name': 'Smith'}]},
        headers=pa_auth_header(email),
    )

    async def _fetch_practitioner_history() -> list[PractitionerHistory]:
        statement = select(PractitionerHistory).where(
            col(PractitionerHistory.entity_id) == practitioner.id
        )
        return list((await route_db_session.scalars(statement)).all())

    [history_row] = run_on_app_event_loop(client, _fetch_practitioner_history)
    # The only column of the practitioner's own row that changed is who entered their identity.
    assert set(history_row.updated or {}) == {'identity_entered_by'}
    assert fetch_event_types_about_records_on_app_event_loop(
        client, route_db_session, practitioner
    ) == [EventType.PRACTITIONER_PROFILE_CHANGED]


def test_reading_a_profile_whose_address_has_only_its_first_line_returns_the_rest_empty(
    client, pa_auth_header, route_db_session
):
    """Staff or an import may have entered part of an address, which the route must show and not reject."""
    email, _ = make_pa_with_sign_in_email_on_app_event_loop(
        client, route_db_session, residence_line1='1 Main Street'
    )

    response = client.get(_PROFILE_ENDPOINT, headers=pa_auth_header(email))

    assert (response.status_code, response.json()) == (
        200,
        _profile_response_body(
            residence={
                'line1': '1 Main Street',
                'line2': None,
                'city': None,
                'region': None,
                'postal_code': None,
                'country_code': None,
            },
        ),
    )


@pytest.mark.parametrize('country_code', ['usa', 'CA'], ids=['us_written_as_usa', 'canada'])
def test_saving_a_residence_whose_country_code_is_not_us_returns_422(
    client, pa_auth_header, pa, country_code
):
    email, _ = pa

    response = client.patch(
        _PROFILE_ENDPOINT,
        json={'residence': {**_KANSAS_RESIDENCE, 'country_code': country_code}},
        headers=pa_auth_header(email),
    )

    assert (response.status_code, response.json()) == (
        422,
        {
            'code': 'VALIDATION_ERROR',
            'details': ["body.residence.country_code: String should match pattern '^US$'"],
        },
    )


def test_saving_a_residence_with_a_blank_city_returns_422(client, pa_auth_header, pa):
    email, _ = pa

    response = client.patch(
        _PROFILE_ENDPOINT,
        json={'residence': {**_KANSAS_RESIDENCE, 'city': '  '}},
        headers=pa_auth_header(email),
    )

    assert (response.status_code, response.json()) == (
        422,
        {
            'code': 'VALIDATION_ERROR',
            'details': ['body.residence.city: String should have at least 1 character'],
        },
    )


def test_saving_an_other_name_without_a_last_name_returns_422(client, pa_auth_header, pa):
    email, _ = pa

    response = client.patch(
        _PROFILE_ENDPOINT,
        json={'other_names': [{'first_name': 'Jordan'}]},
        headers=pa_auth_header(email),
    )

    assert (response.status_code, response.json()) == (
        422,
        {'code': 'VALIDATION_ERROR', 'details': ['body.other_names.0.last_name: Field required']},
    )


def test_saving_a_legal_name_returns_422(client, pa_auth_header, pa):
    """Legal names come from the PA's registration and cannot be changed through the profile."""
    email, _ = pa

    response = client.patch(
        _PROFILE_ENDPOINT, json={'legal_last_name': 'Changed'}, headers=pa_auth_header(email)
    )

    assert (response.status_code, response.json()) == (
        422,
        {
            'code': 'VALIDATION_ERROR',
            'details': ['body.legal_last_name: Extra inputs are not permitted'],
        },
    )


def test_reading_the_profile_without_a_practitioner_record_returns_404(
    client, pa_auth_header, route_db_session
):
    user_without_practitioner = run_on_app_event_loop(
        client, lambda: make_user(route_db_session, role='licensee')
    )

    response = client.get(
        _PROFILE_ENDPOINT, headers=pa_auth_header(user_without_practitioner.email)
    )

    assert (response.status_code, response.json()) == (
        404,
        {'code': 'NOT_FOUND', 'details': ['You have no practitioner record']},
    )


def test_the_profile_lists_each_field_a_state_verified_with_the_state_and_time(
    client, pa_auth_header, verified_pa
):
    email, _ = verified_pa

    response = client.get(_PROFILE_ENDPOINT, headers=pa_auth_header(email))

    verified_by_kansas = {'state_code': 'KS', 'verified_at': '2026-10-20T00:00:00Z'}
    assert response.json()['data']['verified'] == {
        'date_of_birth': verified_by_kansas,
        'other_names': verified_by_kansas,
        'nccpa_certification_number': verified_by_kansas,
    }


def test_changing_an_nccpa_number_a_state_verified_returns_409_and_emits_no_event(
    client, pa_auth_header, route_db_session, verified_pa
):
    email, practitioner = verified_pa

    response = client.patch(
        _PROFILE_ENDPOINT,
        json={'nccpa_certification_number': '7654321'},
        headers=pa_auth_header(email),
    )

    assert (response.status_code, response.json()) == (
        409,
        {'code': 'VERIFIED_BY_STATE', 'details': ['nccpa_certification_number']},
    )
    assert (
        fetch_event_types_about_records_on_app_event_loop(client, route_db_session, practitioner)
        == []
    )


def test_changing_a_date_of_birth_and_other_names_a_state_verified_returns_409_and_emits_no_event(
    client, pa_auth_header, route_db_session, verified_pa
):
    email, practitioner = verified_pa

    response = client.patch(
        _PROFILE_ENDPOINT,
        json={'date_of_birth': '1988-03-15', 'other_names': [{'last_name': 'Jones'}]},
        headers=pa_auth_header(email),
    )

    assert (response.status_code, response.json()) == (
        409,
        {'code': 'VERIFIED_BY_STATE', 'details': ['date_of_birth', 'other_names']},
    )
    assert (
        fetch_event_types_about_records_on_app_event_loop(client, route_db_session, practitioner)
        == []
    )


def test_filling_in_an_empty_date_of_birth_in_an_identity_a_state_verified_succeeds(
    client, pa_auth_header, route_db_session
):
    """A state's import can mark a PA's identity verified before it knows their date of birth, so the PA may fill it in once."""
    email, _ = make_pa_with_sign_in_email_on_app_event_loop(
        client,
        route_db_session,
        date_of_birth=None,
        identity_verified_by_state='KS',
        identity_verified_at=_VERIFIED_AT,
    )

    response = client.patch(
        _PROFILE_ENDPOINT, json={'date_of_birth': '1988-03-14'}, headers=pa_auth_header(email)
    )

    verified_by_kansas = {'state_code': 'KS', 'verified_at': '2026-10-20T00:00:00Z'}
    assert (response.status_code, response.json()) == (
        200,
        _profile_response_body(
            date_of_birth='1988-03-14',
            verified={'date_of_birth': verified_by_kansas, 'other_names': verified_by_kansas},
        ),
    )


def test_saving_verified_fields_with_the_values_they_already_have_succeeds(
    client, pa_auth_header, route_db_session, verified_pa
):
    """The form sends every field on each save, so a verified field sent unchanged must not be refused."""
    email, practitioner = verified_pa

    response = client.patch(
        _PROFILE_ENDPOINT,
        json={
            'date_of_birth': '1988-03-14',
            'nccpa_certification_number': '1234567',
            'other_names': [{'last_name': 'Smith'}],
            'residence': _KANSAS_RESIDENCE,
        },
        headers=pa_auth_header(email),
    )

    assert (response.status_code, response.json()['data']['residence']) == (
        200,
        {**_KANSAS_RESIDENCE, 'line2': None},
    )
    # The event is for the address, the one field that changed.
    assert fetch_event_types_about_records_on_app_event_loop(
        client, route_db_session, practitioner
    ) == [EventType.PRACTITIONER_PROFILE_CHANGED]
