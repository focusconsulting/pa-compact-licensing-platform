"""Fails a route test whose transaction changes a record without an event (constitution Principle VI)."""

from __future__ import annotations

from sqlalchemy import Insert, event
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import ORMExecuteState, Session


class RecordGuard:
    """Checks that every change to a record is announced with an event.

    It watches one session. Each time the session commits a history row without also writing
    a ``domain_events`` row, it adds a line to ``violations``. A history row is how every
    write shows it changed a record, so a commit with one and no event is a change that no
    handler will ever see.
    """

    def __init__(self, session: AsyncSession) -> None:
        """Start watching ``session``."""
        self.violations: list[str] = []
        self._history_tables: set[str] = set()
        self._event_emitted = False
        # SQLAlchemy's events fire on the synchronous session that the async session wraps.
        sync_session = session.sync_session
        event.listen(sync_session, 'do_orm_execute', self._note_inserted_row)
        event.listen(sync_session, 'before_commit', self._record_violation_on_commit)
        event.listen(sync_session, 'after_rollback', self._forget_inserted_rows)

    def _note_inserted_row(self, state: ORMExecuteState) -> None:
        """Note an insert into a history table or into ``domain_events``; ignore every other statement."""
        statement = state.statement
        if not isinstance(statement, Insert):
            return
        table = statement.table.name
        if table.endswith('_history'):
            self._history_tables.add(table)
        elif table == 'domain_events':
            self._event_emitted = True

    def _record_violation_on_commit(self, session: Session) -> None:
        """Add a violation when the transaction being committed wrote history and no event, then start counting again."""
        if self._history_tables and not self._event_emitted:
            self.violations.append(
                f'Committed {", ".join(sorted(self._history_tables))} with no domain_events row'
            )
        self._forget_inserted_rows(session)

    def _forget_inserted_rows(self, _session: Session) -> None:
        """Forget what the finished transaction inserted. SQLAlchemy passes the session, which is not used."""
        self._history_tables.clear()
        self._event_emitted = False
