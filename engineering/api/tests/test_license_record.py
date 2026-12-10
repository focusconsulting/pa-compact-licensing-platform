"""The license-record service: finding or creating a license, linking it to one PA, and recording each change."""

import uuid
from dataclasses import replace
from datetime import date

import pytest
from sqlalchemy.exc import IntegrityError
from sqlmodel import col, select

from licensing_api.context import ChangeContext
from licensing_api.repo import license_record
from licensing_api.repo.domain_event import DomainEvent
from licensing_api.repo.history import QualifyingLicenseHistory
from licensing_api.repo.license_record import (
    LicenseChange,
    LicenseFields,
    MatchKeys,
    classify_license_change,
    find_practitioner,
    record_license,
)
from licensing_api.repo.practitioner import PractitionerSsn
from licensing_api.repo.qualifying_license import LicenseSource, LicenseStatus
from tests.factories import get_system_user_id, make_practitioner, make_user

_FIELDS = LicenseFields(
    license_number='PA-1001',
    state_reported_status=LicenseStatus.ACTIVE,
    status_effective_on=date(2024, 1, 1),
    issued_on=date(2024, 1, 1),
    expires_on=date(2026, 12, 31),
    is_unrestricted=True,
)


async def _context(session):
    return ChangeContext(await get_system_user_id(session), 'req-license')


async def _make_pa_with_ssn(session, ssn_last4='6789', **overrides):
    """Insert a PA named Pat Assistant, born 1990-01-01, with an SSN ending ``ssn_last4``."""
    practitioner = await make_practitioner(session, **overrides)
    session.add(
        PractitionerSsn(
            practitioner_id=practitioner.id,
            ssn_ciphertext=b'ciphertext',
            ssn_key_version=1,
            ssn_lookup_hash=uuid.uuid4().bytes,
            ssn_last4=ssn_last4,
            created_by=await get_system_user_id(session),
        )
    )
    await session.flush()
    return practitioner


def _identity_of_pat(**overrides):
    keys = {
        'first_name': ' pat ',
        'last_name': 'ASSISTANT',
        'date_of_birth': date(1990, 1, 1),
        'ssn_last4': '6789',
    }
    return MatchKeys(**(keys | overrides))


async def _record(session, fields=_FIELDS, **kwargs):
    kwargs.setdefault('source', LicenseSource.MANUAL)
    return await record_license(
        session, await _context(session), state_code='KS', fields=fields, **kwargs
    )


async def _event_types(session, license):
    statement = (
        select(DomainEvent.type)
        .where(col(DomainEvent.aggregate_id) == license.id)
        .where(col(DomainEvent.aggregate_type) == 'qualifying_licenses')
        .order_by(col(DomainEvent.id))
    )
    return list((await session.scalars(statement)).all())


async def _history_count(session, license):
    statement = select(QualifyingLicenseHistory).where(
        col(QualifyingLicenseHistory.entity_id) == license.id
    )
    return len((await session.scalars(statement)).all())


async def test_the_npi_alone_finds_the_pa_who_entered_it(db_session):
    pa = await make_practitioner(db_session, npi='1234567890')

    assert await find_practitioner(db_session, MatchKeys(npi=' 1234567890 ')) == pa.id


async def test_the_name_birth_date_and_ssn_digits_together_find_the_pa(db_session):
    pa = await _make_pa_with_ssn(db_session)

    assert await find_practitioner(db_session, _identity_of_pat()) == pa.id


@pytest.mark.parametrize(
    'keys',
    [
        {'first_name': 'Pat', 'last_name': 'Assistant'},
        {'ssn_last4': '6789', 'date_of_birth': date(1990, 1, 1)},
    ],
    ids=['name_only', 'ssn_digits_and_birth_date_only'],
)
async def test_some_but_not_all_identity_keys_find_no_pa(db_session, keys):
    await _make_pa_with_ssn(db_session)

    assert await find_practitioner(db_session, MatchKeys(**keys)) is None


async def test_identity_keys_matching_two_pas_find_neither(db_session):
    await _make_pa_with_ssn(db_session)
    await _make_pa_with_ssn(db_session)

    assert await find_practitioner(db_session, _identity_of_pat()) is None


async def test_an_npi_and_identity_keys_naming_the_same_pa_find_that_pa(db_session):
    pa = await _make_pa_with_ssn(db_session, npi='1234567890')

    found = await find_practitioner(db_session, replace(_identity_of_pat(), npi='1234567890'))

    assert found == pa.id


async def test_an_npi_and_identity_keys_naming_different_pas_find_neither(db_session):
    await _make_pa_with_ssn(db_session)
    await make_practitioner(db_session, npi='1234567890')

    found = await find_practitioner(db_session, replace(_identity_of_pat(), npi='1234567890'))

    assert found is None


async def test_an_npi_matching_nobody_finds_no_pa(db_session):
    assert await find_practitioner(db_session, MatchKeys(npi='0000000000')) is None


async def test_no_keys_find_no_pa(db_session):
    assert await find_practitioner(db_session, MatchKeys()) is None


async def test_a_blank_npi_is_ignored_and_the_identity_keys_find_the_pa(db_session):
    pa = await _make_pa_with_ssn(db_session)

    assert await find_practitioner(db_session, _identity_of_pat(npi='   ')) == pa.id


async def test_ssn_digits_with_surrounding_spaces_find_the_pa(db_session):
    pa = await _make_pa_with_ssn(db_session)

    assert await find_practitioner(db_session, _identity_of_pat(ssn_last4=' 6789 ')) == pa.id


async def test_a_blank_name_counts_as_missing_and_finds_no_pa(db_session):
    await _make_pa_with_ssn(db_session, legal_first_name='')

    assert await find_practitioner(db_session, _identity_of_pat(first_name='  ')) is None


async def test_a_new_license_matching_one_pa_is_created_linked_and_recorded(db_session):
    pa = await make_practitioner(db_session, npi='1234567890')

    recorded = await _record(db_session, match=MatchKeys(npi='1234567890'))

    assert (
        recorded.created,
        recorded.linked_by_this_write,
        recorded.link_conflict,
        recorded.changes,
    ) == (True, True, False, frozenset({LicenseChange.OTHER}))
    assert (recorded.license.practitioner_id, recorded.license.source) == (pa.id, 'manual')
    assert await _event_types(db_session, recorded.license) == ['qualifying_license.recorded']
    assert await _history_count(db_session, recorded.license) == 1


async def test_a_new_license_matching_no_pa_is_created_unlinked(db_session):
    recorded = await _record(db_session, match=MatchKeys(npi='0000000000'))

    assert (recorded.created, recorded.linked_by_this_write) == (True, False)
    assert recorded.license.practitioner_id is None
    assert await _event_types(db_session, recorded.license) == ['qualifying_license.recorded']


async def test_writing_the_same_license_again_records_nothing(db_session):
    first = await _record(db_session)

    again = await _record(db_session)

    assert (again.license.id, again.created, again.changes) == (
        first.license.id,
        False,
        frozenset(),
    )
    assert await _history_count(db_session, first.license) == 1
    assert await _event_types(db_session, first.license) == ['qualifying_license.recorded']


async def test_a_later_expiry_is_recorded_as_a_renewal(db_session):
    first = await _record(db_session)

    renewed = await _record(db_session, replace(_FIELDS, expires_on=date(2028, 12, 31)))

    assert renewed.changes == frozenset({LicenseChange.RENEWAL})
    assert await _event_types(db_session, first.license) == [
        'qualifying_license.recorded',
        'qualifying_license.renewed',
    ]


async def test_an_earlier_expiry_is_recorded_as_another_change_with_no_renewal(db_session):
    first = await _record(db_session)

    corrected = await _record(db_session, replace(_FIELDS, expires_on=date(2026, 6, 30)))

    assert corrected.changes == frozenset({LicenseChange.OTHER})
    assert await _event_types(db_session, first.license) == ['qualifying_license.recorded']


async def test_a_status_leaving_active_is_recorded_as_a_deactivation(db_session):
    first = await _record(db_session)

    lapsed = await _record(db_session, replace(_FIELDS, state_reported_status=LicenseStatus.LAPSED))

    assert lapsed.changes == frozenset({LicenseChange.DEACTIVATION})
    assert await _event_types(db_session, first.license) == [
        'qualifying_license.recorded',
        'qualifying_license.status_changed',
    ]


async def test_a_status_returning_to_active_is_recorded_as_a_reinstatement(db_session):
    await _record(db_session, replace(_FIELDS, state_reported_status=LicenseStatus.INACTIVE))

    reinstated = await _record(db_session)

    assert reinstated.changes == frozenset({LicenseChange.REINSTATEMENT})


async def test_a_later_write_naming_the_pa_links_a_license_recorded_unlinked(db_session):
    pa = await make_practitioner(db_session, npi='1234567890')
    first = await _record(db_session)

    linked = await _record(db_session, match=MatchKeys(npi='1234567890'))

    assert (linked.created, linked.linked_by_this_write, linked.license.practitioner_id) == (
        False,
        True,
        pa.id,
    )
    assert await _event_types(db_session, first.license) == [
        'qualifying_license.recorded',
        'qualifying_license.recorded',
    ]


async def test_a_write_naming_another_pa_leaves_the_license_with_the_first(db_session):
    first_pa = await make_practitioner(db_session)
    other_pa = await make_practitioner(db_session)
    await _record(db_session, practitioner_id=first_pa.id)

    again = await _record(db_session, practitioner_id=other_pa.id)

    assert (again.license.practitioner_id, again.link_conflict, again.changes) == (
        first_pa.id,
        True,
        frozenset(),
    )


async def test_a_write_naming_another_pa_changes_none_of_the_license_s_fields(db_session):
    first_pa = await make_practitioner(db_session)
    other_pa = await make_practitioner(db_session)
    first = await _record(db_session, practitioner_id=first_pa.id)

    again = await _record(
        db_session,
        replace(_FIELDS, state_reported_status=LicenseStatus.LAPSED),
        practitioner_id=other_pa.id,
    )

    assert (again.license.state_reported_status, again.link_conflict, again.changes) == (
        'active',
        True,
        frozenset(),
    )
    assert await _history_count(db_session, first.license) == 1
    assert await _event_types(db_session, first.license) == ['qualifying_license.recorded']


async def test_a_number_with_other_spaces_and_capitals_updates_the_same_license(db_session):
    first = await _record(db_session)

    renewed = await _record(
        db_session, replace(_FIELDS, license_number=' pa-1001 ', expires_on=date(2028, 12, 31))
    )

    assert (renewed.license.id, renewed.license.license_number, renewed.created) == (
        first.license.id,
        'PA-1001',
        False,
    )


async def test_a_license_another_write_created_first_is_updated_not_created_twice(
    db_session, monkeypatch
):
    first = await _record(db_session)
    lock_license = license_record._lock_license
    calls = 0

    async def _lock_license_missing_on_first_call(*args):
        nonlocal calls
        calls += 1
        return None if calls == 1 else await lock_license(*args)

    monkeypatch.setattr(license_record, '_lock_license', _lock_license_missing_on_first_call)

    renewed = await _record(db_session, replace(_FIELDS, expires_on=date(2028, 12, 31)))

    assert (renewed.license.id, renewed.created, renewed.changes) == (
        first.license.id,
        False,
        frozenset({LicenseChange.RENEWAL}),
    )


async def test_a_license_in_a_state_that_does_not_exist_raises_an_integrity_error(db_session):
    with pytest.raises(IntegrityError):
        await record_license(
            db_session,
            await _context(db_session),
            state_code='ZZ',
            fields=_FIELDS,
            source=LicenseSource.MANUAL,
        )


async def test_a_write_keeps_the_state_s_verification_and_records_the_new_source(db_session):
    reviewer = await make_user(db_session, role='state_staff', state_code='KS')
    first = await _record(db_session)
    first.license.verified_by = reviewer.id
    first.license.verified_at = first.license.created_at
    await db_session.flush()

    uploaded = await _record(db_session, source=LicenseSource.UPLOAD)

    assert (uploaded.license.verified_by, uploaded.license.source) == (reviewer.id, 'upload')
    assert uploaded.changes == frozenset({LicenseChange.OTHER})


def test_a_termination_date_is_classified_as_a_deactivation():
    previous = {'state_reported_status': 'active', 'terminated_on': None}

    changes = classify_license_change(previous, {'terminated_on': '2026-05-01'})

    assert changes == frozenset({LicenseChange.DEACTIVATION})


def test_a_renewal_and_a_status_change_together_are_both_classified():
    previous = {'state_reported_status': 'expired', 'expires_on': '2025-12-31'}
    updated = {'state_reported_status': 'active', 'expires_on': '2027-12-31'}

    changes = classify_license_change(previous, updated)

    assert changes == frozenset({LicenseChange.RENEWAL, LicenseChange.REINSTATEMENT})


def test_a_status_change_between_two_inactive_statuses_is_classified_as_another_change():
    changes = classify_license_change(
        {'state_reported_status': 'expired'}, {'state_reported_status': 'lapsed'}
    )

    assert changes == frozenset({LicenseChange.OTHER})
