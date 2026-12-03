"""Which documents a caller may see: the owner's record decides (Rule 4 §4.5).

Each function returns a condition on ``Document`` for a route's query, so a document outside
the caller's scope is never loaded and answers ``404`` (constitution Principle II).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import ColumnElement, and_, exists, or_, select, true
from sqlalchemy.orm import Mapped
from sqlmodel import col

from licensing_api.repo.adverse_action import AdverseAction
from licensing_api.repo.document import Document, DocumentOwnerType
from licensing_api.repo.participation_application import ParticipationApplication
from licensing_api.repo.privilege import Privilege
from licensing_api.repo.privilege_request import PrivilegeRequest
from licensing_api.repo.qualifying_license import QualifyingLicense
from licensing_api.repo.sii_report import SiiReport


def visible_to_practitioner(practitioner_id: int | None, user_id: int) -> ColumnElement[bool]:
    """The documents a PA may see: those of their practitioner record, applications, and privilege
    requests, and what they uploaded that is not attached yet. Never adverse-action or SII
    documents (ML §8.C).

    ``practitioner_id`` is None for a user who has no practitioner record yet. They see only
    their own unattached uploads.
    """
    unattached = and_(col(Document.owner_type).is_(None), col(Document.created_by) == user_id)
    if practitioner_id is None:
        return unattached
    return or_(
        unattached,
        and_(
            col(Document.owner_type) == DocumentOwnerType.PRACTITIONER,
            col(Document.owner_id) == practitioner_id,
        ),
        _owned_by(
            DocumentOwnerType.PARTICIPATION_APPLICATION,
            ParticipationApplication,
            col(ParticipationApplication.practitioner_id) == practitioner_id,
        ),
        _owned_by(
            DocumentOwnerType.PRIVILEGE_REQUEST,
            PrivilegeRequest,
            col(PrivilegeRequest.practitioner_id) == practitioner_id,
        ),
    )


def visible_to_state(state_code: str) -> ColumnElement[bool]:
    """One state's documents: its cases and uploads, and those of PAs licensed or privileged there.

    An application belongs to its state of qualifying license and a privilege request to its
    remote state; a practitioner's, adverse action's, or SII report's documents are seen by the
    reporting state and every state where the PA holds a license or privilege, the states that
    are told about them. Unattached uploads belong to the state they were uploaded for.
    """
    state_code = state_code.upper()
    return or_(
        and_(
            or_(
                col(Document.owner_type).is_(None),
                col(Document.owner_type) == DocumentOwnerType.INGESTION_BATCH,
            ),
            col(Document.uploaded_in_state) == state_code,
        ),
        and_(
            col(Document.owner_type) == DocumentOwnerType.STATE,
            col(Document.owner_key) == state_code,
        ),
        and_(
            col(Document.owner_type) == DocumentOwnerType.PRACTITIONER,
            _holds_license_or_privilege_in_state(col(Document.owner_id), state_code),
        ),
        _owned_by(
            DocumentOwnerType.PARTICIPATION_APPLICATION,
            ParticipationApplication,
            col(ParticipationApplication.sql_state_code) == state_code,
        ),
        _owned_by(
            DocumentOwnerType.PRIVILEGE_REQUEST,
            PrivilegeRequest,
            col(PrivilegeRequest.remote_state_code) == state_code,
        ),
        _owned_by(
            DocumentOwnerType.ADVERSE_ACTION,
            AdverseAction,
            or_(
                col(AdverseAction.reporting_state_code) == state_code,
                _holds_license_or_privilege_in_state(
                    col(AdverseAction.practitioner_id), state_code
                ),
            ),
        ),
        _owned_by(
            DocumentOwnerType.SII_REPORT,
            SiiReport,
            or_(
                col(SiiReport.reporting_state_code) == state_code,
                _holds_license_or_privilege_in_state(col(SiiReport.practitioner_id), state_code),
            ),
        ),
    )


def visible_to_commission() -> ColumnElement[bool]:
    """Every document: the Commission reads every state's records."""
    return true()


def _owned_by(
    owner_type: DocumentOwnerType, model: Any, condition: ColumnElement[bool]
) -> ColumnElement[bool]:
    return and_(
        col(Document.owner_type) == owner_type,
        exists(select(1).where(col(model.id) == col(Document.owner_id), condition)),
    )


def _holds_license_or_privilege_in_state(
    practitioner_id_column: Mapped[int] | Mapped[int | None], state_code: str
) -> ColumnElement[bool]:
    """Whether the PA holds a qualifying license or a privilege in the state, as
    ``notifications.recipients.states_holding`` counts it.

    ``practitioner_id_column`` is the column of the outer query that holds the PA's ID, not
    one ID: the condition is evaluated for each row of that query.
    """
    return or_(
        exists(
            select(1).where(
                col(QualifyingLicense.practitioner_id) == practitioner_id_column,
                col(QualifyingLicense.state_code) == state_code,
            )
        ),
        exists(
            select(1).where(
                col(Privilege.practitioner_id) == practitioner_id_column,
                col(Privilege.remote_state_code) == state_code,
            )
        ),
    )
