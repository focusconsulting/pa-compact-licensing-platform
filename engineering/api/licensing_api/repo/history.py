"""History tables: each change to a record adds one row to that record's history table (ADR-0005, ADR-0008).

A history row is never changed or deleted, except that expunging a record may blank values in it.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import insert
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import Field, SQLModel

from licensing_api.repo.adverse_action import AdverseAction
from licensing_api.repo.base import AuditColumns, TimestampTZ, get_entity_ref, utc_now
from licensing_api.repo.document import Document
from licensing_api.repo.fee import Fee
from licensing_api.repo.participation_application import ParticipationApplication
from licensing_api.repo.practitioner import Practitioner, PractitionerOtherName
from licensing_api.repo.privilege import Privilege
from licensing_api.repo.privilege_request import PrivilegeRequest
from licensing_api.repo.qualifying_license import QualifyingLicense
from licensing_api.repo.sii_report import SiiReport
from licensing_api.repo.state import State
from licensing_api.repo.state_contact import StateContact
from licensing_api.repo.transaction import Transaction

if TYPE_CHECKING:
    # Annotations only: licensing_api.context imports the repo package, so a runtime import would be circular.
    from licensing_api.context import ChangeContext

# The fields a snapshot leaves out: a record's keys, and the columns that say who created and
# updated it and when. The history row has its own columns for the record's key, the time,
# and the user.
_UNTRACKED_FIELDS = frozenset(
    {'id', 'public_id', 'created_at', 'created_by', 'updated_at', 'updated_by'}
)


class HistoryRecord(SQLModel):
    """Columns shared by every history table. Each subclass adds ``entity_id`` pointing at its entity.

    JSON fields use ``sa_type``, not ``sa_column``: a Column object cannot be shared by several tables.
    """

    id: int | None = Field(default=None, primary_key=True)
    changed_at: datetime = Field(default_factory=utc_now, sa_type=TimestampTZ)
    changed_by: int = Field(foreign_key='users.id')
    # When the change took effect, if different from when it was recorded.
    effective_at: datetime | None = Field(default=None, sa_type=TimestampTZ)
    previous: dict[str, Any] | None = Field(default=None, sa_type=JSONB)
    updated: dict[str, Any] | None = Field(default=None, sa_type=JSONB)
    removed: dict[str, Any] | None = Field(default=None, sa_type=JSONB)

    @property
    def took_effect_at(self) -> datetime:
        """When the change took effect: ``effective_at``, or when it was recorded if that is unset."""
        return self.effective_at or self.changed_at


class PractitionerHistory(HistoryRecord, table=True):
    """Every change to a practitioner."""

    # SQLModel defines __tablename__ as a declared_attr method; assigning a string is its documented way to name a table.
    __tablename__ = 'practitioners_history'  # type: ignore[assignment]

    entity_id: int = Field(foreign_key='practitioners.id')


class PractitionerOtherNameHistory(HistoryRecord, table=True):
    """Every name a PA added to or removed from their other names."""

    # SQLModel defines __tablename__ as a declared_attr method; assigning a string is its documented way to name a table.
    __tablename__ = 'practitioner_other_names_history'  # type: ignore[assignment]

    entity_id: int = Field(foreign_key='practitioner_other_names.id')


class QualifyingLicenseHistory(HistoryRecord, table=True):
    """Every change to a qualifying license."""

    # SQLModel defines __tablename__ as a declared_attr method; assigning a string is its documented way to name a table.
    __tablename__ = 'qualifying_licenses_history'  # type: ignore[assignment]

    entity_id: int = Field(foreign_key='qualifying_licenses.id')


class ParticipationApplicationHistory(HistoryRecord, table=True):
    """Every change to a participation application."""

    # SQLModel defines __tablename__ as a declared_attr method; assigning a string is its documented way to name a table.
    __tablename__ = 'participation_applications_history'  # type: ignore[assignment]

    entity_id: int = Field(foreign_key='participation_applications.id')


class PrivilegeRequestHistory(HistoryRecord, table=True):
    """Every change to a privilege request."""

    # SQLModel defines __tablename__ as a declared_attr method; assigning a string is its documented way to name a table.
    __tablename__ = 'privilege_requests_history'  # type: ignore[assignment]

    entity_id: int = Field(foreign_key='privilege_requests.id')


class PrivilegeHistory(HistoryRecord, table=True):
    """Every change to a privilege."""

    # SQLModel defines __tablename__ as a declared_attr method; assigning a string is its documented way to name a table.
    __tablename__ = 'privileges_history'  # type: ignore[assignment]

    entity_id: int = Field(foreign_key='privileges.id')


class AdverseActionHistory(HistoryRecord, table=True):
    """Every update a reporting state makes to an adverse action (Rule 4 §4.4(b)(3))."""

    # SQLModel defines __tablename__ as a declared_attr method; assigning a string is its documented way to name a table.
    __tablename__ = 'adverse_actions_history'  # type: ignore[assignment]

    entity_id: int = Field(foreign_key='adverse_actions.id')


class SiiReportHistory(HistoryRecord, table=True):
    """Every change to a significant investigative information (SII) report."""

    # SQLModel defines __tablename__ as a declared_attr method; assigning a string is its documented way to name a table.
    __tablename__ = 'sii_reports_history'  # type: ignore[assignment]

    entity_id: int = Field(foreign_key='sii_reports.id')


class StateHistory(HistoryRecord, table=True):
    """Changes to a state's configuration. Keyed by ``state_code``: states have no numeric id."""

    # SQLModel defines __tablename__ as a declared_attr method; assigning a string is its documented way to name a table.
    __tablename__ = 'states_history'  # type: ignore[assignment]

    state_code: str = Field(foreign_key='states.code', max_length=2)


class FeeHistory(HistoryRecord, table=True):
    """Every change to a fee schedule row."""

    # SQLModel defines __tablename__ as a declared_attr method; assigning a string is its documented way to name a table.
    __tablename__ = 'fees_history'  # type: ignore[assignment]

    entity_id: int = Field(foreign_key='fees.id')


class StateContactHistory(HistoryRecord, table=True):
    """Every change to a state's notification contacts."""

    # SQLModel defines __tablename__ as a declared_attr method; assigning a string is its documented way to name a table.
    __tablename__ = 'state_contacts_history'  # type: ignore[assignment]

    entity_id: int = Field(foreign_key='state_contacts.id')


class DocumentHistory(HistoryRecord, table=True):
    """Every change to a document: its upload, scan result, and owner."""

    # SQLModel defines __tablename__ as a declared_attr method; assigning a string is its documented way to name a table.
    __tablename__ = 'documents_history'  # type: ignore[assignment]

    entity_id: int = Field(foreign_key='documents.id')


class TransactionHistory(HistoryRecord, table=True):
    """Every change to a transaction's status."""

    # SQLModel defines __tablename__ as a declared_attr method; assigning a string is its documented way to name a table.
    __tablename__ = 'transactions_history'  # type: ignore[assignment]

    entity_id: int = Field(foreign_key='transactions.id')


_HISTORY_TABLES: Mapping[type[SQLModel], type[HistoryRecord]] = {
    Practitioner: PractitionerHistory,
    PractitionerOtherName: PractitionerOtherNameHistory,
    QualifyingLicense: QualifyingLicenseHistory,
    ParticipationApplication: ParticipationApplicationHistory,
    PrivilegeRequest: PrivilegeRequestHistory,
    Privilege: PrivilegeHistory,
    AdverseAction: AdverseActionHistory,
    SiiReport: SiiReportHistory,
    State: StateHistory,
    Fee: FeeHistory,
    StateContact: StateContactHistory,
    Document: DocumentHistory,
    Transaction: TransactionHistory,
}


async def set_fields_with_history(
    session: AsyncSession, ctx: ChangeContext, entity: AuditColumns, values: Mapping[str, Any]
) -> None:
    """Set ``values`` on ``entity`` and record the change in its history table, in the caller's transaction.

    Fields that already hold their value are left out. When none differ, nothing is written and
    the row's ``updated_by`` stays as it was.
    """
    differing = {name: value for name, value in values.items() if getattr(entity, name) != value}
    if not differing:
        return
    before = snapshot_entity(entity)
    for name, value in differing.items():
        setattr(entity, name, value)
    entity.updated_by = ctx.user_id
    await write_history(session, ctx, entity, before=before)


def snapshot_entity(entity: SQLModel) -> dict[str, Any]:
    """Return a copy of the entity's fields, as JSON values, leaving out its keys and its created and updated columns.

    Take a snapshot before changing the entity and pass it to ``write_history`` as ``before``.
    """
    return entity.model_dump(mode='json', exclude=set(_UNTRACKED_FIELDS))


async def write_history(
    session: AsyncSession,
    ctx: ChangeContext,
    entity: SQLModel,
    *,
    before: Mapping[str, Any] | None,
    effective_at: datetime | None = None,
) -> HistoryRecord | None:
    """Record one change to ``entity`` in its history table, in the caller's transaction.

    ``before`` is ``snapshot_entity(entity)`` from before the change, or None for a new row.
    ``effective_at`` is when the change took effect, if that differs from now. The history
    row holds the whole ``before`` as ``previous``, the fields that changed to a value as
    ``updated``, and the fields that changed to null, with their old values, as ``removed``.
    Returns the history row, or writes nothing and returns None when no field changed.
    """
    history_table = _HISTORY_TABLES.get(type(entity))
    if history_table is None:
        raise ValueError(f'{type(entity).__name__} has no history table')
    await session.flush()
    after = snapshot_entity(entity)
    changed = [
        field for field, value in after.items() if before is None or before.get(field) != value
    ]
    if before is not None and not changed:
        return None
    updated = {field: after[field] for field in changed if after[field] is not None}
    removed = {
        field: before[field] for field in changed if before is not None and after[field] is None
    }
    ref = get_entity_ref(entity)
    key = {'state_code': ref.key} if history_table is StateHistory else {'entity_id': ref.id}
    statement = (
        insert(history_table)
        .values(
            **key,
            changed_by=ctx.user_id,
            effective_at=effective_at,
            previous=dict(before) if before is not None else None,
            updated=updated or None,
            removed=removed or None,
        )
        .returning(history_table)
    )
    return (await session.scalars(statement)).one()
