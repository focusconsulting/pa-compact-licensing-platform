"""A state's qualifying licenses: its staff record one, and read one back with its history.

Both routes need ``write`` in the state in the path, and reach only that state's licenses
(Rule 4 §4.6(a)). Only a member state records licenses, because a linked license lets its
state read the PA's private record. Each write goes through ``record_license``, which links a
license to a PA only on one exact match (``engineering/docs/qualifying-licenses.md``).

A license is recorded with ``PUT`` on the collection, not on a path that names it, because a
license is identified by its number, which is in the body, and the caller does not know whether
the state already has it.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any, Self
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.consts import StateCodeInPath
from licensing_api.context import ChangeContext, get_change_context
from licensing_api.dependencies import get_db_session
from licensing_api.errors import AppError, ErrorCode, ErrorResponse
from licensing_api.permissions import Permission, require
from licensing_api.repo.history import QualifyingLicenseHistory
from licensing_api.repo.license_record import (
    LicenseChange,
    LicenseFields,
    MatchKeys,
    classify_license_change,
    record_license,
)
from licensing_api.repo.practitioner import Practitioner
from licensing_api.repo.qualifying_license import LicenseSource, LicenseStatus, QualifyingLicense
from licensing_api.repo.state import State
from licensing_api.repo.status import LicenseComputedStatus, QualifyingLicenseStatus
from licensing_api.repo.user import User
from licensing_api.responses import Data, example

states = APIRouter(prefix='/qualifying-licenses')

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]

_LICENSE_NOT_FOUND_RESPONSE: dict[int | str, dict[str, Any]] = {
    404: {'model': ErrorResponse, 'description': 'No such license in this state'}
}
_RECORD_LICENSE_ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    404: {'model': ErrorResponse, 'description': 'No such member state'},
    409: {'model': ErrorResponse, 'description': 'The license is linked to another PA'},
}
# A history row's field that records which state user verified the license, not something staff changed.
_HIDDEN_HISTORY_FIELDS = frozenset({'verified_by'})
_EXAMPLE_LICENSE = {
    'id': '0b9a3f4e-2d1c-4e8b-9a7f-6c5d4e3b2a10',
    'state_code': 'KS',
    'license_number': 'PA-000123',
    'state_reported_status': 'active',
    'status_effective_on': '2024-01-01',
    'issued_on': '2024-01-01',
    'expires_on': '2027-12-31',
    'is_unrestricted': True,
    'source': 'manual',
    'status': 'active',
    'practitioner_id': '5f2c8e1a-7b3d-4c9e-8a1f-2d6b4e9c0a37',
    'verified_at': None,
}


class MatchKeysIn(BaseModel):
    """Who the license belongs to: the NPI, or all four of the legal name, birth date, and SSN's last four digits."""

    model_config = ConfigDict(extra='forbid')

    npi: Annotated[str, StringConstraints(pattern=r'^\d{10}$')] | None = None
    first_name: Name | None = None
    last_name: Name | None = None
    date_of_birth: date | None = None
    ssn_last4: Annotated[str, StringConstraints(pattern=r'^\d{4}$')] | None = None


class LicenseIn(BaseModel):
    """A license as the state reports it, and optionally who it belongs to."""

    model_config = ConfigDict(
        extra='forbid',
        json_schema_extra=example(
            license_number='PA-000123',
            state_reported_status=LicenseStatus.ACTIVE,
            status_effective_on='2024-01-01',
            issued_on='2024-01-01',
            expires_on='2027-12-31',
            is_unrestricted=True,
            match={'npi': '1234567890'},
        ),
    )

    license_number: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)
    ]
    state_reported_status: LicenseStatus
    status_effective_on: date
    issued_on: date | None
    expires_on: date | None
    is_unrestricted: bool
    match: MatchKeysIn | None = None

    @model_validator(mode='after')
    def _require_issued_on_not_after_expires_on(self) -> Self:
        """Reject a license whose issue date is after its expiry date."""
        if self.issued_on and self.expires_on and self.issued_on > self.expires_on:
            raise ValueError('issued_on must be on or before expires_on')
        return self


class LicenseOut(BaseModel):
    """A qualifying license. ``status`` is whether it is in effect today, worked out from its dates and the state's status."""

    id: UUID
    state_code: str
    license_number: str
    state_reported_status: LicenseStatus
    status_effective_on: date
    issued_on: date | None
    expires_on: date | None
    is_unrestricted: bool
    source: LicenseSource
    status: LicenseComputedStatus
    practitioner_id: UUID | None
    verified_at: datetime | None


class RecordedLicenseOut(BaseModel):
    """The license after a write, and what the write did."""

    model_config = ConfigDict(
        json_schema_extra=example(license=_EXAMPLE_LICENSE, created=True, linked_by_this_write=True)
    )

    license: LicenseOut
    created: bool
    linked_by_this_write: bool


class LicenseHistoryEntry(BaseModel):
    """One change to a license: when, what kind, and which fields changed."""

    changed_at: datetime
    changes: list[LicenseChange]
    changed_fields: list[str]


class LicenseDetailOut(LicenseOut):
    """A qualifying license with its history, newest first."""

    model_config = ConfigDict(
        json_schema_extra=example(
            **_EXAMPLE_LICENSE,
            history=[
                {
                    'changed_at': '2026-12-01T15:00:00Z',
                    'changes': [LicenseChange.RENEWAL],
                    'changed_fields': ['expires_on'],
                }
            ],
        )
    )

    history: list[LicenseHistoryEntry]


Session = Annotated[AsyncSession, Depends(get_db_session)]
CallerWithWriteInState = Annotated[User, require(Permission.WRITE, state_param='state_code')]


@states.put(
    '',
    name="Record a state's qualifying license",
    description=(
        'Creates the license, or updates the one with this number in the state, and links it to '
        'a PA when `match` identifies exactly one. A write that changes nothing records nothing. '
        'A license already linked to a PA stays with them: a write whose `match` names someone '
        'else saves nothing and is `409 LINKED_TO_ANOTHER_PA`. A state that is not a member is '
        '`404`.'
    ),
    responses=_RECORD_LICENSE_ERROR_RESPONSES,
)
async def put_qualifying_license(
    state_code: StateCodeInPath,
    body: LicenseIn,
    _caller: CallerWithWriteInState,
    ctx: Annotated[ChangeContext, Depends(get_change_context)],
    session: Session,
) -> Data[RecordedLicenseOut]:
    """Create or update the license in ``body`` for the state, and return it with what the write did."""
    state = await session.get(State, state_code.upper())
    if state is None or not state.is_member:
        raise AppError(404, ErrorCode.NotFound, [f'No such member state: {state_code.upper()}'])
    match = MatchKeys(**body.match.model_dump()) if body.match else None
    fields = LicenseFields(**body.model_dump(exclude={'match'}))
    recorded = await record_license(
        session,
        ctx,
        state_code=state_code.upper(),
        fields=fields,
        source=LicenseSource.MANUAL,
        match=match,
    )
    if recorded.link_conflict:
        raise build_linked_to_another_pa_error()
    await session.commit()
    return Data(
        data=RecordedLicenseOut(
            license=await _build_license_response(session, recorded.license),
            created=recorded.created,
            linked_by_this_write=recorded.linked_by_this_write,
        )
    )


@states.get(
    '/{license_id}',
    name="Get a state's qualifying license",
    description=(
        "One of the state's licenses, with each change labelled a renewal, deactivation, "
        'reinstatement, or other.'
    ),
    responses=_LICENSE_NOT_FOUND_RESPONSE,
)
async def get_qualifying_license(
    state_code: StateCodeInPath, license_id: UUID, _caller: CallerWithWriteInState, session: Session
) -> Data[LicenseDetailOut]:
    """Return one of the state's licenses, with each change in its history labelled a renewal, deactivation, reinstatement, or other."""
    statement = select(QualifyingLicense).where(
        col(QualifyingLicense.public_id) == license_id,
        col(QualifyingLicense.state_code) == state_code.upper(),
    )
    license = (await session.execute(statement)).scalar_one_or_none()
    if license is None:
        raise AppError(404, ErrorCode.NotFound, ['No such license in this state'])
    response = await _build_license_response(session, license)
    return Data(
        data=LicenseDetailOut(
            **response.model_dump(), history=await _list_license_history(session, license)
        )
    )


def build_linked_to_another_pa_error() -> AppError:
    """Build the ``409`` for a write that names a PA other than the one the license is linked to."""
    return AppError(
        409,
        ErrorCode.LinkedToAnotherPa,
        ['This license is linked to another PA; check who it belongs to'],
    )


async def _build_license_response(session: AsyncSession, license: QualifyingLicense) -> LicenseOut:
    """Build the response for ``license``, with today's status and the linked PA's public ID."""
    status_statement = select(QualifyingLicenseStatus.status).where(
        col(QualifyingLicenseStatus.qualifying_license_id) == license.id
    )
    practitioner_public_id = None
    if license.practitioner_id is not None:
        practitioner_public_id = await session.scalar(
            select(Practitioner.public_id).where(col(Practitioner.id) == license.practitioner_id)
        )
    return LicenseOut(
        id=license.public_id,
        state_code=license.state_code,
        license_number=license.license_number,
        state_reported_status=LicenseStatus(license.state_reported_status),
        status_effective_on=license.status_effective_on,
        issued_on=license.issued_on,
        expires_on=license.expires_on,
        is_unrestricted=license.is_unrestricted,
        source=LicenseSource(license.source),
        # The status view has a row for every license.
        status=LicenseComputedStatus((await session.execute(status_statement)).scalar_one()),
        practitioner_id=practitioner_public_id,
        verified_at=license.verified_at,
    )


async def _list_license_history(
    session: AsyncSession, license: QualifyingLicense
) -> list[LicenseHistoryEntry]:
    """Return the license's history, newest first, each change labelled with its kinds."""
    statement = (
        select(QualifyingLicenseHistory)
        .where(col(QualifyingLicenseHistory.entity_id) == license.id)
        .order_by(col(QualifyingLicenseHistory.id).desc())
    )
    entries = []
    for row in (await session.execute(statement)).scalars():
        changed = set(row.updated or {}) | set(row.removed or {})
        entries.append(
            LicenseHistoryEntry(
                changed_at=row.changed_at,
                changes=sorted(classify_license_change(row.previous, row.updated or {})),
                changed_fields=sorted(changed - _HIDDEN_HISTORY_FIELDS),
            )
        )
    return entries
