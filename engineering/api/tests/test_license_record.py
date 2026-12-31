"""The license-record service: finding or creating a license, linking it to one PA, and recording each change."""

import uuid
from dataclasses import replace
from datetime import date
from typing import Any

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.context import ChangeContext
from licensing_api.repo import license_record
from licensing_api.repo.history import QualifyingLicenseHistory
from licensing_api.repo.license_record import (
    LicenseChange,
    LicenseFields,
    MatchKeys,
    RecordedLicense,
    classify_license_change,
    find_practitioner_id_by_match_keys,
    record_license,
)
from licensing_api.repo.practitioner import Practitioner, PractitionerSsn
from licensing_api.repo.qualifying_license import LicenseSource, LicenseStatus, QualifyingLicense
from tests.event_helpers import fetch_event_types_about_records
from tests.factories import get_system_user_id, make_practitioner, make_user

_ACTIVE_LICENSE_FIELDS = LicenseFields(
    license_number='PA-1001',
    state_reported_status=LicenseStatus.ACTIVE,
    status_effective_on=date(2024, 1, 1),
    issued_on=date(2024, 1, 1),
    expires_on=date(2026, 12, 31),
    is_unrestricted=True,
)


async def _build_system_user_change_context(session: AsyncSession) -> ChangeContext:
    """Return a change context that records a write as made by the system user."""
    return ChangeContext(await get_system_user_id(session), 'req-license')


async def _make_pa_with_ssn(
    session: AsyncSession, ssn_last4: str = '6789', **practitioner_overrides: Any
) -> Practitioner:
    """Insert a PA named Pat Assistant, born 1990-01-01, with an SSN ending ``ssn_last4``."""
    practitioner = await make_practitioner(session, **practitioner_overrides)
    assert practitioner.id is not None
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


def _match_keys_for_pat_assistant(**overrides: Any) -> MatchKeys:
    """Return the name, date of birth and last four SSN digits of the PA ``_make_pa_with_ssn`` inserts.

    The name is written with other spaces and capitals than the stored "Pat Assistant",
    because matching ignores both.
    """
    keys = {
        'first_name': ' pat ',
        'last_name': 'ASSISTANT',
        'date_of_birth': date(1990, 1, 1),
        'ssn_last4': '6789',
    }
    return MatchKeys(**(keys | overrides))


async def _record_ks_license_entered_manually(
    session: AsyncSession,
    fields: LicenseFields = _ACTIVE_LICENSE_FIELDS,
    *,
    match: MatchKeys | None = None,
    practitioner_id: int | None = None,
) -> RecordedLicense:
    """Record ``fields`` as a Kansas license that staff typed in, written by the system user."""
    return await record_license(
        session,
        await _build_system_user_change_context(session),
        state_code='KS',
        fields=fields,
        source=LicenseSource.MANUAL,
        match=match,
        practitioner_id=practitioner_id,
    )


async def _fetch_license_history_rows(
    session: AsyncSession, license: QualifyingLicense
) -> list[QualifyingLicenseHistory]:
    """Return every history row written about ``license``, oldest first."""
    statement = (
        select(QualifyingLicenseHistory)
        .where(col(QualifyingLicenseHistory.entity_id) == license.id)
        .order_by(col(QualifyingLicenseHistory.id))
    )
    return list((await session.scalars(statement)).all())


async def test_the_npi_alone_finds_the_pa_who_entered_it(db_session):
    pa = await make_practitioner(db_session, npi='1234567890')

    # The spaces around the NPI are ignored.
    assert (
        await find_practitioner_id_by_match_keys(db_session, MatchKeys(npi=' 1234567890 ')) == pa.id
    )


async def test_the_name_birth_date_and_ssn_digits_together_find_the_pa(db_session):
    pa = await _make_pa_with_ssn(db_session)

    assert (
        await find_practitioner_id_by_match_keys(db_session, _match_keys_for_pat_assistant())
        == pa.id
    )


@pytest.mark.parametrize(
    'two_of_the_four_keys',
    [
        {'first_name': 'Pat', 'last_name': 'Assistant'},
        {'ssn_last4': '6789', 'date_of_birth': date(1990, 1, 1)},
    ],
    ids=['name_only', 'ssn_digits_and_birth_date_only'],
)
async def test_only_some_of_the_name_birth_date_and_ssn_digits_find_no_pa(
    db_session, two_of_the_four_keys
):
    await _make_pa_with_ssn(db_session)

    assert (
        await find_practitioner_id_by_match_keys(db_session, MatchKeys(**two_of_the_four_keys))
        is None
    )


async def test_a_name_birth_date_and_ssn_digits_matching_two_pas_find_neither(db_session):
    await _make_pa_with_ssn(db_session)
    await _make_pa_with_ssn(db_session)

    assert (
        await find_practitioner_id_by_match_keys(db_session, _match_keys_for_pat_assistant())
        is None
    )


async def test_an_npi_and_a_name_birth_date_and_ssn_digits_of_the_same_pa_find_that_pa(db_session):
    pa = await _make_pa_with_ssn(db_session, npi='1234567890')

    found = await find_practitioner_id_by_match_keys(
        db_session, replace(_match_keys_for_pat_assistant(), npi='1234567890')
    )

    assert found == pa.id


async def test_an_npi_of_one_pa_and_a_name_birth_date_and_ssn_digits_of_another_find_neither(
    db_session,
):
    await _make_pa_with_ssn(db_session)
    await make_practitioner(db_session, npi='1234567890')

    found = await find_practitioner_id_by_match_keys(
        db_session, replace(_match_keys_for_pat_assistant(), npi='1234567890')
    )

    assert found is None


async def test_an_npi_matching_nobody_finds_no_pa(db_session):
    assert await find_practitioner_id_by_match_keys(db_session, MatchKeys(npi='0000000000')) is None


async def test_no_keys_find_no_pa(db_session):
    assert await find_practitioner_id_by_match_keys(db_session, MatchKeys()) is None


async def test_a_blank_npi_is_ignored_and_the_name_birth_date_and_ssn_digits_find_the_pa(
    db_session,
):
    pa = await _make_pa_with_ssn(db_session)

    assert (
        await find_practitioner_id_by_match_keys(
            db_session, _match_keys_for_pat_assistant(npi='   ')
        )
        == pa.id
    )


async def test_ssn_digits_with_surrounding_spaces_find_the_pa(db_session):
    pa = await _make_pa_with_ssn(db_session)

    assert (
        await find_practitioner_id_by_match_keys(
            db_session, _match_keys_for_pat_assistant(ssn_last4=' 6789 ')
        )
        == pa.id
    )


async def test_a_blank_name_counts_as_missing_and_finds_no_pa(db_session):
    await _make_pa_with_ssn(db_session, legal_first_name='')

    assert (
        await find_practitioner_id_by_match_keys(
            db_session, _match_keys_for_pat_assistant(first_name='  ')
        )
        is None
    )


async def test_a_new_license_matching_one_pa_is_created_linked_to_that_pa(db_session):
    pa = await make_practitioner(db_session, npi='1234567890')

    recorded = await _record_ks_license_entered_manually(
        db_session, match=MatchKeys(npi='1234567890')
    )

    assert (
        recorded.created,
        recorded.linked_by_this_write,
        recorded.link_conflict,
        recorded.changes,
    ) == (True, True, False, frozenset({LicenseChange.OTHER}))
    assert (recorded.license.practitioner_id, recorded.license.source) == (pa.id, 'manual')


async def test_a_new_license_matching_one_pa_emits_one_recorded_event(db_session):
    await make_practitioner(db_session, npi='1234567890')

    recorded = await _record_ks_license_entered_manually(
        db_session, match=MatchKeys(npi='1234567890')
    )

    assert await fetch_event_types_about_records(db_session, recorded.license) == [
        'qualifying_license.recorded'
    ]


async def test_a_new_license_matching_one_pa_writes_one_history_row_holding_every_field(
    db_session,
):
    pa = await make_practitioner(db_session, npi='1234567890')

    recorded = await _record_ks_license_entered_manually(
        db_session, match=MatchKeys(npi='1234567890')
    )

    history_rows = await _fetch_license_history_rows(db_session, recorded.license)
    assert [history_row.updated for history_row in history_rows] == [
        {
            'state_code': 'KS',
            'license_number': 'PA-1001',
            'state_reported_status': 'active',
            'status_effective_on': '2024-01-01',
            'issued_on': '2024-01-01',
            'expires_on': '2026-12-31',
            'is_unrestricted': True,
            'source': 'manual',
            'practitioner_id': pa.id,
        }
    ]


async def test_a_new_license_matching_no_pa_is_created_with_no_pa(db_session):
    recorded = await _record_ks_license_entered_manually(
        db_session, match=MatchKeys(npi='0000000000')
    )

    assert (recorded.created, recorded.linked_by_this_write) == (True, False)
    assert recorded.license.practitioner_id is None
    assert await fetch_event_types_about_records(db_session, recorded.license) == [
        'qualifying_license.recorded'
    ]


async def test_writing_the_same_license_again_records_no_history_row_and_no_event(db_session):
    first_write = await _record_ks_license_entered_manually(db_session)
    history_after_first_write = await _fetch_license_history_rows(db_session, first_write.license)

    second_write = await _record_ks_license_entered_manually(db_session)

    assert (second_write.license.id, second_write.created, second_write.changes) == (
        first_write.license.id,
        False,
        frozenset(),
    )
    assert len(history_after_first_write) == 1
    assert (
        await _fetch_license_history_rows(db_session, first_write.license)
        == history_after_first_write
    )
    assert await fetch_event_types_about_records(db_session, first_write.license) == [
        'qualifying_license.recorded'
    ]


async def test_a_later_expiry_is_recorded_as_a_renewal(db_session):
    first_write = await _record_ks_license_entered_manually(db_session)

    renewed = await _record_ks_license_entered_manually(
        db_session, replace(_ACTIVE_LICENSE_FIELDS, expires_on=date(2028, 12, 31))
    )

    assert renewed.changes == frozenset({LicenseChange.RENEWAL})
    assert await fetch_event_types_about_records(db_session, first_write.license) == [
        'qualifying_license.recorded',
        'qualifying_license.renewed',
    ]


async def test_an_earlier_expiry_is_recorded_as_an_other_change_and_not_a_renewal(db_session):
    """``LicenseChange.OTHER`` is a change that is not a renewal, a deactivation or a reinstatement."""
    first_write = await _record_ks_license_entered_manually(db_session)

    corrected = await _record_ks_license_entered_manually(
        db_session, replace(_ACTIVE_LICENSE_FIELDS, expires_on=date(2026, 6, 30))
    )

    assert corrected.changes == frozenset({LicenseChange.OTHER})
    assert await fetch_event_types_about_records(db_session, first_write.license) == [
        'qualifying_license.recorded'
    ]


async def test_a_status_leaving_active_is_recorded_as_a_deactivation(db_session):
    first_write = await _record_ks_license_entered_manually(db_session)

    lapsed = await _record_ks_license_entered_manually(
        db_session, replace(_ACTIVE_LICENSE_FIELDS, state_reported_status=LicenseStatus.LAPSED)
    )

    assert lapsed.changes == frozenset({LicenseChange.DEACTIVATION})
    assert await fetch_event_types_about_records(db_session, first_write.license) == [
        'qualifying_license.recorded',
        'qualifying_license.status_changed',
    ]


async def test_a_status_returning_to_active_is_recorded_as_a_reinstatement(db_session):
    await _record_ks_license_entered_manually(
        db_session, replace(_ACTIVE_LICENSE_FIELDS, state_reported_status=LicenseStatus.INACTIVE)
    )

    reinstated = await _record_ks_license_entered_manually(db_session)

    assert reinstated.changes == frozenset({LicenseChange.REINSTATEMENT})


async def test_a_later_write_matching_a_pa_links_a_license_first_recorded_with_no_pa(db_session):
    pa = await make_practitioner(db_session, npi='1234567890')
    first_write = await _record_ks_license_entered_manually(db_session)

    linked = await _record_ks_license_entered_manually(
        db_session, match=MatchKeys(npi='1234567890')
    )

    assert (linked.created, linked.linked_by_this_write, linked.license.practitioner_id) == (
        False,
        True,
        pa.id,
    )
    assert await fetch_event_types_about_records(db_session, first_write.license) == [
        'qualifying_license.recorded',
        'qualifying_license.recorded',
    ]


async def test_a_write_for_another_pa_keeps_the_first_pa_and_changes_none_of_the_licenses_fields(
    db_session,
):
    first_pa = await make_practitioner(db_session)
    other_pa = await make_practitioner(db_session)
    first_write = await _record_ks_license_entered_manually(db_session, practitioner_id=first_pa.id)
    history_after_first_write = await _fetch_license_history_rows(db_session, first_write.license)

    second_write = await _record_ks_license_entered_manually(
        db_session,
        replace(_ACTIVE_LICENSE_FIELDS, state_reported_status=LicenseStatus.LAPSED),
        practitioner_id=other_pa.id,
    )

    assert (
        second_write.license.practitioner_id,
        second_write.license.state_reported_status,
        second_write.link_conflict,
        second_write.changes,
    ) == (first_pa.id, 'active', True, frozenset())
    assert (
        await _fetch_license_history_rows(db_session, first_write.license)
        == history_after_first_write
    )
    assert await fetch_event_types_about_records(db_session, first_write.license) == [
        'qualifying_license.recorded'
    ]


async def test_a_number_with_other_spaces_and_capitals_updates_the_same_license(db_session):
    # ' pa-1001 ' is the stored 'PA-1001' once trimmed and put in capitals.
    first_write = await _record_ks_license_entered_manually(db_session)

    renewed = await _record_ks_license_entered_manually(
        db_session,
        replace(_ACTIVE_LICENSE_FIELDS, license_number=' pa-1001 ', expires_on=date(2028, 12, 31)),
    )

    assert (renewed.license.id, renewed.license.license_number, renewed.created) == (
        first_write.license.id,
        'PA-1001',
        False,
    )


async def test_a_license_another_write_created_first_is_updated_not_created_twice(
    db_session, monkeypatch
):
    """Two writes of a new license can both look for it and find nothing; the second must then update the license the first one created.

    To stand for that second write, ``_lock_license``, which looks the license up, is replaced
    so that its first call finds nothing although the license exists.
    """
    first_write = await _record_ks_license_entered_manually(db_session)
    lock_license = license_record._lock_license
    lock_license_call_count = 0

    async def _lock_license_missing_on_first_call(
        session: AsyncSession, state_code: str, license_number: str
    ) -> QualifyingLicense | None:
        nonlocal lock_license_call_count
        lock_license_call_count += 1
        if lock_license_call_count == 1:
            return None
        return await lock_license(session, state_code, license_number)

    monkeypatch.setattr(license_record, '_lock_license', _lock_license_missing_on_first_call)

    renewed = await _record_ks_license_entered_manually(
        db_session, replace(_ACTIVE_LICENSE_FIELDS, expires_on=date(2028, 12, 31))
    )

    assert (renewed.license.id, renewed.created, renewed.changes) == (
        first_write.license.id,
        False,
        frozenset({LicenseChange.RENEWAL}),
    )


async def test_a_license_in_a_state_that_does_not_exist_raises_an_integrity_error(db_session):
    with pytest.raises(IntegrityError):
        await record_license(
            db_session,
            await _build_system_user_change_context(db_session),
            state_code='ZZ',
            fields=_ACTIVE_LICENSE_FIELDS,
            source=LicenseSource.MANUAL,
        )


async def test_a_write_keeps_the_states_verification_and_records_the_new_source(db_session):
    ks_state_staff = await make_user(db_session, role='state_staff', state_code='KS')
    first_write = await _record_ks_license_entered_manually(db_session)
    first_write.license.verified_by = ks_state_staff.id
    first_write.license.verified_at = first_write.license.created_at
    await db_session.flush()

    uploaded = await record_license(
        db_session,
        await _build_system_user_change_context(db_session),
        state_code='KS',
        fields=_ACTIVE_LICENSE_FIELDS,
        source=LicenseSource.UPLOAD,
    )

    assert (uploaded.license.verified_by, uploaded.license.source) == (
        ks_state_staff.id,
        'upload',
    )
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


def test_a_status_change_between_two_inactive_statuses_is_classified_as_an_other_change():
    changes = classify_license_change(
        {'state_reported_status': 'expired'}, {'state_reported_status': 'lapsed'}
    )

    assert changes == frozenset({LicenseChange.OTHER})
