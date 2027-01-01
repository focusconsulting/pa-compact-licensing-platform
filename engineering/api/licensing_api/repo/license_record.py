"""Creates and updates qualifying licenses. Every write of one goes through ``record_license``:
the route a state's staff record a license with, and a state's decision that a PA is eligible.

A license is found by its state and number, or created. It is linked to a PA only when the
NPI, or the name, birth date, and SSN digits given with it, identify exactly one PA, because
linking lets the license's state read the PA's private record (Rule 4 §4.6(a)). A write that
names a different PA from the one a license is linked to changes nothing. ``record_license``
does not write the ``verified_by`` and ``verified_at`` columns, which the state that issued
the license sets when it finds the PA eligible.
``engineering/docs/qualifying-licenses.md`` describes the rules.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import date
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from sqlalchemy import ColumnElement, SQLColumnExpression, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from licensing_api.repo import history
from licensing_api.repo.domain_event import EventType, emit_event
from licensing_api.repo.practitioner import Practitioner, PractitionerSsn
from licensing_api.repo.qualifying_license import (
    LicenseSource,
    LicenseStatus,
    QualifyingLicense,
    normalize_license_number,
)

if TYPE_CHECKING:
    from sqlalchemy import Select

    from licensing_api.context import ChangeContext

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class LicenseFields:
    """What the issuing state says about a license (Rule 4 §4.3(c)(11))."""

    license_number: str
    state_reported_status: LicenseStatus
    status_effective_on: date
    issued_on: date | None
    expires_on: date | None
    is_unrestricted: bool


@dataclass(frozen=True)
class MatchKeys:
    """What identifies the PA a license belongs to: the NPI, or all four of the name, birth date, and SSN digits."""

    npi: str | None = None
    first_name: str | None = None
    last_name: str | None = None
    date_of_birth: date | None = None
    ssn_last4: str | None = None


class LicenseChange(StrEnum):
    """The kind of change one history row records, so code that reacts can tell a renewal from a deactivation."""

    RENEWAL = 'renewal'
    DEACTIVATION = 'deactivation'
    REINSTATEMENT = 'reinstatement'
    OTHER = 'other'


@dataclass(frozen=True)
class RecordedLicense:
    """What one write did. ``changes`` is empty when the write changed nothing.

    ``link_conflict`` is true when the write named a PA other than the one the license is
    already linked to. Such a write changes nothing, so the license stays as the first PA's.
    """

    license: QualifyingLicense
    created: bool
    linked_by_this_write: bool
    link_conflict: bool
    changes: frozenset[LicenseChange]


async def record_license(
    session: AsyncSession,
    ctx: ChangeContext,
    *,
    state_code: str,
    fields: LicenseFields,
    source: LicenseSource,
    match: MatchKeys | None = None,
    practitioner_id: int | None = None,
) -> RecordedLicense:
    """Create or update the license ``fields`` describes in ``state_code``, link it to a PA if one is identified, and record the change.

    The PA is ``practitioner_id`` when the caller knows it, or else the one PA ``match``
    identifies. In the caller's transaction, a change writes one history row and then emits
    ``qualifying_license.recorded`` (created, or first linked), ``.status_changed`` (the
    state-reported status changed), and ``.renewed`` (the expiry moved later). A write that
    changes nothing, or that names a PA other than the one the license is linked to, records
    nothing. The license number is compared and stored without surrounding spaces and in
    capitals. The caller checks that its user may write in ``state_code``, and commits.
    """
    fields = replace(fields, license_number=normalize_license_number(fields.license_number))
    target = practitioner_id
    if target is None and match is not None:
        target = await find_practitioner_id_by_match_keys(session, match)
    license, created = await _lock_or_create_license(session, ctx, state_code, fields, source)
    if target is not None and license.practitioner_id not in (None, target):
        logger.warning(
            'License write named a PA other than the one it is linked to; nothing was changed',
            extra={'qualifying_license_id': license.id, 'request_id': ctx.request_id},
        )
        return RecordedLicense(license, False, False, True, frozenset())

    before = None if created else history.snapshot_entity(license)
    _copy_reported_fields_onto_license(license, fields, source)
    linked_by_this_write = target is not None and license.practitioner_id is None
    if linked_by_this_write:
        license.practitioner_id = target
    if before is not None and history.snapshot_entity(license) == before:
        return RecordedLicense(license, False, False, False, frozenset())

    license.updated_by = ctx.user_id
    session.add(license)
    row = await history.write_history(session, ctx, license, before=before)
    # write_history returns None only for a change to no field, which returned above.
    assert row is not None
    changes = classify_license_change(before, row.updated or {})
    await _emit_license_events(
        session, ctx, license, before, changes, recorded=created or linked_by_this_write
    )
    return RecordedLicense(license, created, linked_by_this_write, False, changes)


async def find_practitioner_id_by_match_keys(session: AsyncSession, match: MatchKeys) -> int | None:
    """Return the ID of the one PA ``match`` identifies, or None when it identifies none or several.

    The NPI on its own is enough. Without it, the legal first and last name (trimmed,
    whatever their capitals), the date of birth, and the SSN's last four digits must all be
    given and all match. When both are given they must name the same PA. No match, several
    matches, some but not all of the four, or keys that name different PAs is None. Each key
    is trimmed, and a key that is blank once trimmed counts as not given.
    """
    match = _without_blank_keys(match)
    identity = (match.first_name, match.last_name, match.date_of_birth, match.ssn_last4)
    if any(key is not None for key in identity) and not all(key is not None for key in identity):
        return None
    matches: list[set[int]] = []
    if match.npi is not None:
        by_npi = _select_practitioner_ids_by_npi(match.npi)
        matches.append(await _get_up_to_two_matching_practitioner_ids(session, by_npi))
    if all(key is not None for key in identity):
        by_identity = _select_practitioner_ids_by_name_birth_date_and_ssn(match)
        matches.append(await _get_up_to_two_matching_practitioner_ids(session, by_identity))
    if not matches or any(len(ids) != 1 for ids in matches) or len(set.union(*matches)) != 1:
        return None
    return next(iter(matches[0]))


def classify_license_change(
    previous: Mapping[str, Any] | None, updated: Mapping[str, Any]
) -> frozenset[LicenseChange]:
    """Return the kinds of change a license history row records, from its ``previous`` and ``updated`` values.

    A renewal moves the expiry later. A deactivation moves the state-reported status away
    from ``active``, or records the PA's termination. A reinstatement returns the status to
    ``active``. Anything else, including a new license, is ``other``.
    """
    changes: set[LicenseChange] = set()
    if previous is not None:
        old_expiry, new_expiry = previous.get('expires_on'), updated.get('expires_on')
        if old_expiry is not None and new_expiry is not None and new_expiry > old_expiry:
            changes.add(LicenseChange.RENEWAL)
        old_status, new_status = (
            previous.get('state_reported_status'),
            updated.get('state_reported_status'),
        )
        if new_status is not None and new_status != old_status:
            active = LicenseStatus.ACTIVE.value
            if old_status == active:
                changes.add(LicenseChange.DEACTIVATION)
            elif new_status == active:
                changes.add(LicenseChange.REINSTATEMENT)
        if updated.get('terminated_on') is not None:
            changes.add(LicenseChange.DEACTIVATION)
    return frozenset(changes) or frozenset({LicenseChange.OTHER})


def _without_blank_keys(match: MatchKeys) -> MatchKeys:
    """Return ``match`` with each text key trimmed, and set to None when nothing is left."""

    def _trim_or_none(value: str | None) -> str | None:
        return (value or '').strip() or None

    return replace(
        match,
        npi=_trim_or_none(match.npi),
        first_name=_trim_or_none(match.first_name),
        last_name=_trim_or_none(match.last_name),
        ssn_last4=_trim_or_none(match.ssn_last4),
    )


async def _lock_or_create_license(
    session: AsyncSession,
    ctx: ChangeContext,
    state_code: str,
    fields: LicenseFields,
    source: LicenseSource,
) -> tuple[QualifyingLicense, bool]:
    """Return the license with this state and number, locked until the transaction ends, and whether this call created it.

    Two writes of a license that does not exist yet can both find nothing. The database
    allows one license per state and number, so the second insert fails; that write then
    reads and locks the license the first one created and goes on as an update.
    """
    existing = await _lock_license(session, state_code, fields.license_number)
    if existing is not None:
        return existing, False
    license = QualifyingLicense(
        state_code=state_code,
        license_number=fields.license_number,
        state_reported_status=fields.state_reported_status,
        status_effective_on=fields.status_effective_on,
        is_unrestricted=fields.is_unrestricted,
        created_by=ctx.user_id,
    )
    _copy_reported_fields_onto_license(license, fields, source)
    try:
        async with session.begin_nested():
            session.add(license)
    except IntegrityError:
        created_by_another_write = await _lock_license(session, state_code, fields.license_number)
        if created_by_another_write is None:
            raise
        return created_by_another_write, False
    return license, True


async def _lock_license(
    session: AsyncSession, state_code: str, license_number: str
) -> QualifyingLicense | None:
    """Return the license with this state and number, locked until the transaction ends, or None."""
    statement = (
        select(QualifyingLicense)
        .where(
            col(QualifyingLicense.state_code) == state_code,
            col(QualifyingLicense.license_number) == license_number,
        )
        .with_for_update()
    )
    return (await session.execute(statement)).scalar_one_or_none()


def _copy_reported_fields_onto_license(
    license: QualifyingLicense, fields: LicenseFields, source: LicenseSource
) -> None:
    """Set on ``license`` what the state reported in ``fields``, and ``source``, where the report came from.

    The license's number and state are left as they are.
    """
    license.state_reported_status = fields.state_reported_status
    license.status_effective_on = fields.status_effective_on
    license.issued_on = fields.issued_on
    license.expires_on = fields.expires_on
    license.is_unrestricted = fields.is_unrestricted
    license.source = source


async def _emit_license_events(
    session: AsyncSession,
    ctx: ChangeContext,
    license: QualifyingLicense,
    before: Mapping[str, Any] | None,
    changes: frozenset[LicenseChange],
    *,
    recorded: bool,
) -> None:
    """Emit the events one change to ``license`` calls for; ``before`` is its snapshot before the change.

    ``recorded`` is true when the change created the license or first linked it to a PA.
    """
    payload = {'qualifying_license_id': license.id, 'practitioner_id': license.practitioner_id}
    if recorded:
        await emit_event(session, ctx, EventType.QUALIFYING_LICENSE_RECORDED, license, payload)
    if before is None:
        return
    if before['state_reported_status'] != license.state_reported_status:
        await emit_event(
            session, ctx, EventType.QUALIFYING_LICENSE_STATUS_CHANGED, license, payload
        )
    if LicenseChange.RENEWAL in changes:
        await emit_event(session, ctx, EventType.QUALIFYING_LICENSE_RENEWED, license, payload)


async def _get_up_to_two_matching_practitioner_ids(
    session: AsyncSession, statement: Select[tuple[int | None]]
) -> set[int]:
    """Return up to two of the practitioner IDs ``statement`` selects: enough to tell one match from several."""
    rows = await session.execute(statement.limit(2))
    return {practitioner_id for (practitioner_id,) in rows if practitioner_id is not None}


def _select_practitioner_ids_by_npi(npi: str) -> Select[tuple[int | None]]:
    """Build the query for the IDs of the PAs whose NPI is ``npi``."""
    return select(col(Practitioner.id)).where(col(Practitioner.npi) == npi)


def _select_practitioner_ids_by_name_birth_date_and_ssn(
    match: MatchKeys,
) -> Select[tuple[int | None]]:
    """Build the query for the IDs of the PAs whose legal name, birth date, and SSN's last four digits all equal ``match``'s."""

    def _trim_and_lowercase(column: SQLColumnExpression[str | None]) -> ColumnElement[str]:
        return func.lower(func.trim(column))

    first_name = _trim_and_lowercase(col(Practitioner.legal_first_name))
    last_name = _trim_and_lowercase(col(Practitioner.legal_last_name))
    return (
        select(col(Practitioner.id))
        .join(PractitionerSsn, col(PractitionerSsn.practitioner_id) == col(Practitioner.id))
        .where(
            first_name == (match.first_name or '').lower(),
            last_name == (match.last_name or '').lower(),
            col(Practitioner.date_of_birth) == match.date_of_birth,
            col(PractitionerSsn.ssn_last4) == match.ssn_last4,
        )
    )
