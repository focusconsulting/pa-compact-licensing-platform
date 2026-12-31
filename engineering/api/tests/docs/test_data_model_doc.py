"""The profile field groups listed in ``docs/data-model.md`` match the ``practitioners`` model.

The document is where a reader looks up which profile fields are verified together, so these
tests fail when a column is added or renamed without the document being updated.
"""

import re
from pathlib import Path

from sqlmodel import SQLModel

import licensing_api.repo  # noqa: F401 -- registers every table model on SQLModel.metadata
from licensing_api.repo.practitioner import Practitioner

_DATA_MODEL_DOC_PATH = Path(__file__).parents[3] / 'docs/data-model.md'

# Each group has three columns of its own: who entered its fields, which state verified them,
# and when.
_COLUMN_SUFFIXES_OF_EVERY_GROUP = ('entered_by', 'verified_by_state', 'verified_at')

# Columns that belong to no group: keys, the current state of qualifying license, NPI and the
# FSMB ID (which have no entered-by or verified columns), and the created and updated columns.
_COLUMNS_IN_NO_GROUP = {
    'id',
    'public_id',
    'user_id',
    'current_qualifying_license_state_code',
    'npi',
    'fsmb_fid',
    'created_at',
    'created_by',
    'updated_at',
    'updated_by',
}


def _read_documented_field_groups() -> dict[str, list[str]]:
    """Return each group named in the document's "Field groups" table, with the names it lists as that group's fields."""
    section = _DATA_MODEL_DOC_PATH.read_text().split('#### Field groups\n')[1].split('\n#')[0]
    rows = (line.split('|')[1:-1] for line in section.splitlines() if line.startswith('| `'))
    return {
        re.findall(r'`([a-z_]+)`', cells[0])[0]: re.findall(r'`([a-z_0-9]+)`', cells[1])
        for cells in rows
    }


def _get_practitioner_column_names() -> set[str]:
    # The ignore: SQLModel adds __table__ when the class is created, so the type checker does not see it.
    return set(Practitioner.__table__.columns.keys())  # type: ignore[attr-defined]


def test_every_documented_group_has_its_entered_by_and_verified_columns():
    expected = {
        f'{group}_{suffix}'
        for group in _read_documented_field_groups()
        for suffix in _COLUMN_SUFFIXES_OF_EVERY_GROUP
    }
    assert expected <= _get_practitioner_column_names()


def test_every_profile_column_is_documented_in_exactly_one_group():
    columns = _get_practitioner_column_names()
    listed = [
        name
        for fields in _read_documented_field_groups().values()
        for name in fields
        if name in columns
    ]
    group_columns = {c for c in columns if c.endswith(_COLUMN_SUFFIXES_OF_EVERY_GROUP)}
    assert sorted(listed) == sorted(columns - _COLUMNS_IN_NO_GROUP - group_columns)


def test_every_documented_name_that_is_not_a_column_is_a_table():
    # A group may list a table, such as one holding several rows for each practitioner.
    tables = set(SQLModel.metadata.tables)
    columns = _get_practitioner_column_names()
    others = {
        name
        for fields in _read_documented_field_groups().values()
        for name in fields
        if name not in columns
    }
    assert others <= tables
