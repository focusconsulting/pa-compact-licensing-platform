from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import DateTime, inspect
from sqlmodel import Field, SQLModel

# The form of a handler name and of an audit action: two lower snake case words joined by a
# dot, such as 'notifications.send_welcome' or 'ssn.revealed'. The domain_events section of
# engineering/docs/data-model.md describes handler names.
DOTTED_NAME_PATTERN = re.compile(r'[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*')


class TimestampTZ(DateTime):
    """The column type for every date-and-time column: Postgres ``timestamptz``, which stores the time zone (Principle XIII).

    SQLModel's default for ``datetime`` is a ``TIMESTAMP`` with no time zone.

    A class rather than ``DateTime(timezone=True)`` because SQLModel's ``sa_type``
    takes a type class, which SQLAlchemy instantiates without arguments.
    """

    def __init__(self) -> None:
        super().__init__(timezone=True)


def utc_now() -> datetime:
    """Return the current time as a timezone-aware UTC datetime; the default for timestamp columns."""
    return datetime.now(timezone.utc)


class AuditColumns(SQLModel):
    """The four columns every table has, saying who created and last updated each row, and when (ADR-0005).

    ``updated_at`` and ``updated_by`` may be left unset on insert: the
    ``set_audit_columns`` trigger copies them from ``created_at`` and ``created_by``.
    On update the trigger stamps ``updated_at``; the caller sets ``updated_by``
    from the token (ADR-0004).
    """

    created_at: datetime = Field(default_factory=utc_now, sa_type=TimestampTZ)
    created_by: int = Field(foreign_key='users.id')
    updated_at: datetime | None = Field(default=None, nullable=False, sa_type=TimestampTZ)
    updated_by: int | None = Field(default=None, foreign_key='users.id', nullable=False)


@dataclass(frozen=True)
class EntityRef:
    """A reference to one row, as events and audit log entries store it: the row's table, and its key (ADR-0005).

    ``id`` holds a numeric key and ``key`` a text one, such as a state code; the other is None.
    """

    type: str
    id: int | None
    key: str | None


def get_entity_ref(entity: SQLModel) -> EntityRef:
    """Return the table and key of a row that has been written to the database.

    Raises ``ValueError`` for a row that has not been flushed, which has no key yet, and for a
    row whose key is more than one column.
    """
    state = inspect(entity, raiseerr=True)
    if state.identity is None:
        raise ValueError(f'{type(entity).__name__} has no key yet; flush it before referencing it')
    if len(state.identity) != 1:
        raise ValueError(f'{type(entity).__name__} has a composite key and cannot be referenced')
    table = str(state.mapper.local_table.description)
    value = state.identity[0]
    if isinstance(value, int):
        return EntityRef(type=table, id=value, key=None)
    return EntityRef(type=table, id=None, key=str(value))
