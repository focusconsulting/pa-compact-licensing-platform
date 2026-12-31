"""Helpers for tests that check what was written to the log."""

import logging
from collections.abc import Iterable

# The fields every log record has, such as the time and the line that logged it. They hold no
# data from the caller, and a number in one could match a value a test looks for by chance.
_FIELDS_EVERY_LOG_RECORD_HAS = frozenset(logging.makeLogRecord({}).__dict__)


def render_messages_and_extra_fields(records: Iterable[logging.LogRecord]) -> str:
    """Return each record's message and the fields passed to it as ``extra``, as one text.

    A test that checks a value was not logged searches this text. ``caplog.text`` holds only
    the messages, so it would miss a value logged in an ``extra`` field.
    """
    return '\n'.join(f'{record.getMessage()} {_get_extra_fields(record)}' for record in records)


def _get_extra_fields(record: logging.LogRecord) -> dict[str, object]:
    """Return the fields the caller passed to the record as ``extra``."""
    return {
        name: value
        for name, value in record.__dict__.items()
        if name not in _FIELDS_EVERY_LOG_RECORD_HAS
    }
