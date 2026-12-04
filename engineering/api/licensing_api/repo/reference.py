"""Lookup tables for lists whose values the Commission decides (ADR-0005).

A decision is then a data change, not a code change.
"""

from __future__ import annotations

from enum import StrEnum

from sqlmodel import Field

from licensing_api.repo.base import AuditColumns


class ReferenceValue(AuditColumns):
    """Columns shared by every lookup table. Inactive values stay so existing rows keep their meaning."""

    code: str = Field(primary_key=True)
    label: str
    sort_order: int
    is_active: bool = True


class RefSex(ReferenceValue, table=True):
    """Values for the uniform data set's sex field (Rule 4 §4.3(c)(3)).

    Empty until the Commission decides the values.
    """

    # SQLModel defines __tablename__ as a declared_attr method; assigning a string is its documented way to name a table.
    __tablename__ = 'ref_sex'  # type: ignore[assignment]


class RefAdverseActionType(ReferenceValue, table=True):
    """Kinds of adverse action, seeded from the examples in ML §2.A; the Commission may add more."""

    # SQLModel defines __tablename__ as a declared_attr method; assigning a string is its documented way to name a table.
    __tablename__ = 'ref_adverse_action_types'  # type: ignore[assignment]


class RefNpdbCategory(ReferenceValue, table=True):
    """NPDB basis-for-action categories, optional on an adverse action.

    Empty until the Commission decides the categories.
    """

    # SQLModel defines __tablename__ as a declared_attr method; assigning a string is its documented way to name a table.
    __tablename__ = 'ref_npdb_categories'  # type: ignore[assignment]


class DenialScope(StrEnum):
    """Which decision a denial reason applies to (``applies_to``).

    ``eligibility`` is the state of qualifying license's decision on an application;
    ``privilege`` is a remote state's decision on a privilege request.
    """

    ELIGIBILITY = 'eligibility'
    PRIVILEGE = 'privilege'


class RefDenialReason(ReferenceValue, table=True):
    """Reasons a state may give for a denial; defaults until the Commission confirms the list.

    Never criminal history record information (ML §8.B.4).
    """

    # SQLModel defines __tablename__ as a declared_attr method; assigning a string is its documented way to name a table.
    __tablename__ = 'ref_denial_reasons'  # type: ignore[assignment]

    applies_to: str
