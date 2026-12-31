"""What NCCPA and FSMB answered about a PA whose application a state is reviewing."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Any
from uuid import UUID

from sqlalchemy import Column, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import Field, col, select

from licensing_api.repo.audit_log import write_audit_entry
from licensing_api.repo.base import AuditColumns, TimestampTZ, utc_now
from licensing_api.repo.domain_event import DomainEvent
from licensing_api.repo.participation_application import ParticipationApplication
from licensing_api.repo.state import State

if TYPE_CHECKING:
    # Annotations only: licensing_api.context imports the repo package, so a runtime import would be circular.
    from licensing_api.context import ChangeContext


class LookupProvider(StrEnum):
    """Who was asked (``provider``)."""

    NCCPA = 'nccpa'
    FSMB = 'fsmb'


class LookupOutcome(StrEnum):
    """How a lookup ended (``outcome``)."""

    FOUND = 'found'
    # The provider has no such person.
    NO_MATCH = 'no_match'
    # A search by name and date of birth found more than one person, so none was taken.
    SEVERAL_MATCHES = 'several_matches'
    # The provider knows the person and has no report on them to give.
    NO_REPORT = 'no_report'
    # The provider could not be reached, or gave an answer the client does not accept.
    FAILED = 'failed'


class CredentialLookup(AuditColumns, table=True):
    """One answer from NCCPA or FSMB about a PA. Confidentiality tier: States and Commission.

    A row is written once and never changed: the ``prevent_mutation`` database trigger rejects
    updates and deletes. ``result`` holds the fields the reviewing state is shown, and the
    routes build their responses from it alone. ``raw_response`` holds the provider's whole
    answer, kept to investigate a lookup.
    """

    # SQLModel defines __tablename__ as a declared_attr method; assigning a string is its documented way to name a table.
    __tablename__ = 'credential_lookups'  # type: ignore[assignment]

    id: int | None = Field(default=None, primary_key=True)
    practitioner_id: int = Field(foreign_key='practitioners.id')
    application_id: int = Field(foreign_key='participation_applications.id')
    # The event that caused the lookup. The Worker may run a handler twice for one event, and
    # this is how the second run finds the first run's answer.
    event_id: UUID = Field(foreign_key='domain_events.event_id')
    provider: str
    outcome: str
    fetched_at: datetime = Field(default_factory=utc_now, sa_type=TimestampTZ)
    result: dict[str, Any] = Field(
        default_factory=dict,
        sa_column=Column(JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    )
    raw_response: dict[str, Any] | None = Field(
        default=None, sa_column=Column(JSONB, nullable=True)
    )


async def find_lookup_for_event(
    session: AsyncSession, event_id: UUID, provider: LookupProvider
) -> CredentialLookup | None:
    """Return the lookup this event already caused with ``provider``, or None."""
    statement = select(CredentialLookup).where(
        col(CredentialLookup.event_id) == event_id, col(CredentialLookup.provider) == provider
    )
    return (await session.scalars(statement)).one_or_none()


async def find_latest_lookup(
    session: AsyncSession, application_id: int, provider: LookupProvider
) -> CredentialLookup | None:
    """Return the newest lookup with ``provider`` for this application, or None when there has been none."""
    statement = (
        select(CredentialLookup)
        .where(
            col(CredentialLookup.application_id) == application_id,
            col(CredentialLookup.provider) == provider,
        )
        .order_by(col(CredentialLookup.fetched_at).desc(), col(CredentialLookup.id).desc())
        .limit(1)
    )
    return (await session.scalars(statement)).one_or_none()


async def record_credential_lookup(
    session: AsyncSession,
    ctx: ChangeContext,
    application: ParticipationApplication,
    event: DomainEvent,
    provider: LookupProvider,
    outcome: LookupOutcome,
    *,
    result: dict[str, Any] | None = None,
    raw_response: dict[str, Any] | None = None,
) -> CredentialLookup:
    """Store one answer from ``provider`` about the application's PA, and an audit entry saying the PA was looked up.

    ``result`` is what the reviewing state is shown, and ``raw_response`` the provider's whole
    answer. Both are left out when the provider gave no answer. The caller commits.
    """
    lookup = CredentialLookup(
        practitioner_id=application.practitioner_id,
        application_id=application.id,  # type: ignore[arg-type]  # a loaded application has its id
        event_id=event.event_id,
        provider=provider,
        outcome=outcome,
        result=result or {},
        raw_response=raw_response,
        created_by=ctx.user_id,
    )
    session.add(lookup)
    await write_audit_entry(
        session, ctx, 'credential_lookup.performed', lookup, after={'provider': provider}
    )
    return lookup


def pick_licenses_issued_by_state(lookup: CredentialLookup, state: State) -> list[dict[str, Any]]:
    """Return the licenses in a stored FSMB answer that ``state`` issued, as the Worker stored them.

    FSMB names a license's issuer by the state's code in some reports and its name in others.
    """
    issuer_names = {state.code.casefold(), state.name.casefold()}
    return [
        license
        for license in lookup.result.get('licenses', [])
        if (license['issuer_name'] or '').strip().casefold() in issuer_names
    ]
