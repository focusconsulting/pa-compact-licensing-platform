"""Attestations: the statements a PA must accept, and the record of which ones a PA accepted on an application or a privilege request."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING

from sqlalchemy import ForeignKeyConstraint, func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import Field, col, select
from sqlmodel.sql.expression import SelectOfScalar

from licensing_api.repo.base import AuditColumns, TimestampTZ, utc_now

if TYPE_CHECKING:
    # Annotations only: licensing_api.context imports the repo package, so a runtime import would be circular.
    from licensing_api.context import ChangeContext


class AttestationAppliesTo(StrEnum):
    """What an attestation is for: the PA's participation application or a privilege request."""

    PARTICIPATION = 'participation'
    PRIVILEGE = 'privilege'


# The privilege attestation asked for only in a state whose jurisprudence requirement is an
# attestation. Every other current privilege attestation is asked for in every state.
JURISPRUDENCE_ATTESTATION_CODE = 'jurisprudence'


class Attestation(AuditColumns, table=True):
    """One version of a statement a PA accepts. Only ``retired_at`` ever changes; new wording is a new version."""

    # SQLModel defines __tablename__ as a declared_attr method; assigning a string is its documented way to name a table.
    __tablename__ = 'attestations'  # type: ignore[assignment]

    code: str = Field(primary_key=True)
    version: int = Field(primary_key=True)
    applies_to: str
    state_code: str | None = Field(default=None, foreign_key='states.code')
    sort_order: int
    text: str
    retired_at: datetime | None = Field(default=None, sa_type=TimestampTZ)


class ParticipationApplicationAttestation(AuditColumns, table=True):
    """An attestation a PA accepted on a participation application. Append-only; the latest version per code counts."""

    # SQLModel defines __tablename__ as a declared_attr method; assigning a string is its documented way to name a table.
    __tablename__ = 'participation_application_attestations'  # type: ignore[assignment]
    __table_args__ = (
        ForeignKeyConstraint(
            ['attestation_code', 'attestation_version'],
            ['attestations.code', 'attestations.version'],
        ),
    )

    participation_application_id: int = Field(
        primary_key=True, foreign_key='participation_applications.id'
    )
    attestation_code: str = Field(primary_key=True)
    attestation_version: int = Field(primary_key=True)
    # In the key: a resubmission accepts the same version again (Rule 3 §3.7(a)(1)).
    accepted_at: datetime = Field(default_factory=utc_now, sa_type=TimestampTZ, primary_key=True)


class PrivilegeRequestAttestation(AuditColumns, table=True):
    """An attestation a PA accepted for a privilege request, written once with the request."""

    # SQLModel defines __tablename__ as a declared_attr method; assigning a string is its documented way to name a table.
    __tablename__ = 'privilege_request_attestations'  # type: ignore[assignment]
    __table_args__ = (
        ForeignKeyConstraint(
            ['attestation_code', 'attestation_version'],
            ['attestations.code', 'attestations.version'],
        ),
    )

    privilege_request_id: int = Field(primary_key=True, foreign_key='privilege_requests.id')
    attestation_code: str = Field(primary_key=True)
    attestation_version: int = Field(primary_key=True)


def select_current_attestations(applies_to: AttestationAppliesTo) -> SelectOfScalar[Attestation]:
    """Build the query for the attestations a PA must currently accept for ``applies_to``, in the order to show them.

    For each attestation code that applies in every state, the query returns the highest
    version that has not been retired.
    """
    latest = (
        select(Attestation.code, func.max(Attestation.version).label('version'))
        .where(
            col(Attestation.applies_to) == applies_to,
            col(Attestation.state_code).is_(None),
            col(Attestation.retired_at).is_(None),
        )
        .group_by(col(Attestation.code))
        .subquery()
    )
    return (
        select(Attestation)
        .join(
            latest,
            (col(Attestation.code) == latest.c.code)
            & (col(Attestation.version) == latest.c.version),
        )
        .order_by(col(Attestation.sort_order), col(Attestation.code))
    )


async def accept_participation_attestation(
    session: AsyncSession,
    ctx: ChangeContext,
    application_id: int,
    attestation: Attestation,
    since: datetime | None = None,
) -> None:
    """Record that the PA accepted this version on their application.

    Accepting it again is a no-op, unless every acceptance came before ``since``: the state's
    latest request for information, after which the PA accepts each statement again.
    """
    if attestation.applies_to != AttestationAppliesTo.PARTICIPATION:
        raise ValueError(f'{attestation.code} is not a participation attestation')
    if (attestation.code, attestation.version) in await _get_accepted_attestation_versions(
        session, application_id, since
    ):
        return
    statement = (
        insert(ParticipationApplicationAttestation)
        .values(
            participation_application_id=application_id,
            attestation_code=attestation.code,
            attestation_version=attestation.version,
            accepted_at=utc_now(),
            created_by=ctx.user_id,
        )
        .on_conflict_do_nothing()
    )
    await session.execute(statement)


async def get_out_of_date_attestation_codes(
    session: AsyncSession, application_id: int, since: datetime | None = None
) -> Sequence[str]:
    """Return the codes of current participation attestations the PA still has to accept.

    One is outstanding when the application has no acceptance of its current version, or none
    after ``since`` when given. Submit and resubmit refuse while any are left:
    ``409 ATTESTATIONS_OUT_OF_DATE``.
    """
    current = (
        await session.scalars(select_current_attestations(AttestationAppliesTo.PARTICIPATION))
    ).all()
    accepted = await _get_accepted_attestation_versions(session, application_id, since)
    return [a.code for a in current if (a.code, a.version) not in accepted]


async def _get_accepted_attestation_versions(
    session: AsyncSession, application_id: int, since: datetime | None
) -> set[tuple[str, int]]:
    """Return the ``(code, version)`` of every attestation accepted on the application, or only those accepted after ``since`` when it is given."""
    statement = select(
        ParticipationApplicationAttestation.attestation_code,
        ParticipationApplicationAttestation.attestation_version,
    ).where(col(ParticipationApplicationAttestation.participation_application_id) == application_id)
    if since is not None:
        statement = statement.where(col(ParticipationApplicationAttestation.accepted_at) > since)
    return {(code, version) for code, version in await session.execute(statement)}
