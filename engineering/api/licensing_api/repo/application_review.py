"""What a state's staff read to review an application that names their state as the state of qualifying license."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import ColumnElement, and_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.information_request import get_request_note_after_history_row
from licensing_api.repo.document import Document, DocumentOwnerType
from licensing_api.repo.history import ParticipationApplicationHistory
from licensing_api.repo.participation_application import (
    ApplicationStatus,
    ParticipationApplication,
)
from licensing_api.repo.qualifying_license import QualifyingLicense, normalize_license_number


def is_received_by_state(state_code: str) -> ColumnElement[bool]:
    """Build the condition for the applications a state reviews: those naming it that the PA has submitted (Rule 4 §4.6(a)).

    A draft is the PA's working copy, so the state never sees one.
    """
    return and_(
        col(ParticipationApplication.qualifying_license_state_code) == state_code.upper(),
        col(ParticipationApplication.status) != ApplicationStatus.DRAFT,
    )


@dataclass
class InformationRequest:
    """One request a state made for more information, and the PA's reply once they resubmitted.

    ``documents`` are the files the PA uploaded between the request and the reply.
    """

    requested_at: datetime
    asked_by_user_id: int
    note: str | None
    replied_at: datetime | None = None
    reply: str | None = None
    documents: list[Document] = field(default_factory=list)


async def find_license_on_record(
    session: AsyncSession, state_code: str, claimed_license_number: str | None
) -> QualifyingLicense | None:
    """Return the state's license with the number the PA gave, or None when the state has no such record.

    ``claimed_license_number`` is None when the PA gave no number, which also returns None.
    The number is compared as ``normalize_license_number`` returns it, which is how it is stored.
    """
    if not claimed_license_number:
        return None
    statement = select(QualifyingLicense).where(
        col(QualifyingLicense.state_code) == state_code.upper(),
        col(QualifyingLicense.license_number) == normalize_license_number(claimed_license_number),
    )
    return (await session.scalars(statement)).one_or_none()


async def list_information_requests(
    session: AsyncSession, application_id: int
) -> list[InformationRequest]:
    """Return every request the state made on this application with the PA's reply to it, oldest first.

    A request has no table of its own: it is the history row that set the status to
    ``info_requested``, and its reply is the next row that set it back to ``submitted``.
    """
    history = (
        await session.scalars(
            select(ParticipationApplicationHistory)
            .where(col(ParticipationApplicationHistory.entity_id) == application_id)
            .order_by(
                col(ParticipationApplicationHistory.changed_at),
                col(ParticipationApplicationHistory.id),
            )
        )
    ).all()
    documents = await _get_documents_the_pa_attached(session, application_id)
    requests: list[InformationRequest] = []
    asked_at: datetime | None = None
    for row in history:
        status = (row.updated or {}).get('status')
        if status == ApplicationStatus.INFO_REQUESTED:
            requests.append(
                InformationRequest(
                    row.took_effect_at, row.changed_by, get_request_note_after_history_row(row)
                )
            )
            asked_at = row.changed_at
        elif status == ApplicationStatus.SUBMITTED and asked_at is not None:
            request = requests[-1]
            request.replied_at = row.took_effect_at
            request.reply = (row.updated or {}).get('response_note')
            request.documents = [d for d in documents if asked_at < d.created_at <= row.changed_at]
            asked_at = None
    return requests


async def _get_documents_the_pa_attached(
    session: AsyncSession, application_id: int
) -> Sequence[Document]:
    """Return the documents attached to the application that the PA uploaded, oldest first."""
    statement = (
        select(Document)
        .where(
            col(Document.owner_type) == DocumentOwnerType.PARTICIPATION_APPLICATION,
            col(Document.owner_id) == application_id,
            # A state's own upload is not part of the PA's reply.
            col(Document.uploaded_in_state).is_(None),
        )
        .order_by(col(Document.created_at), col(Document.id))
    )
    return (await session.scalars(statement)).all()


async def find_earlier_denial(
    session: AsyncSession, application: ParticipationApplication
) -> ParticipationApplication | None:
    """Return the PA's latest application the same state found not eligible before this one, or None."""
    statement = (
        select(ParticipationApplication)
        .where(
            col(ParticipationApplication.practitioner_id) == application.practitioner_id,
            col(ParticipationApplication.qualifying_license_state_code)
            == application.qualifying_license_state_code,
            col(ParticipationApplication.status) == ApplicationStatus.DENIED,
            col(ParticipationApplication.id) != application.id,
            col(ParticipationApplication.decided_at) < application.opened_at,
        )
        .order_by(col(ParticipationApplication.decided_at).desc())
        .limit(1)
    )
    return (await session.scalars(statement)).one_or_none()
