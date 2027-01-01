"""Demo data: a practitioner for every application, request, privilege, and license status.

Run by ``just seed demo`` on a database whose migrations have run. It is for local use only,
never a migration (constitution Principle IV), and ``.dockerignore`` keeps it out of the
image. Every date is counted from today, so each record shows its intended status whatever
day the seed runs. Rows get history but no events, so no email goes out.
``engineering/docs/demo.md`` lists who to sign in as.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timezone
from typing import Any, Protocol
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlmodel import SQLModel, col

from licensing_api.config import settings
from licensing_api.context import ChangeContext, get_system_context
from licensing_api.days import add_days, get_compact_today
from licensing_api.repo import history
from licensing_api.repo.adverse_action import AdverseAction, AdverseActionTarget
from licensing_api.repo.attestation import (
    JURISPRUDENCE_ATTESTATION_CODE,
    AttestationAppliesTo,
    PrivilegeRequestAttestation,
    accept_participation_attestation,
    select_current_attestations,
)
from licensing_api.repo.eligibility_decision import PROFILE_FIELD_GROUPS
from licensing_api.repo.fee import Fee, FeeType, get_fee_cents_in_force
from licensing_api.repo.participation_application import (
    ApplicationKind,
    ApplicationStatus,
    ParticipationApplication,
)
from licensing_api.repo.practitioner import Practitioner
from licensing_api.repo.privilege import AdministratorStatus, DeactivationReason, Privilege
from licensing_api.repo.privilege_request import PrivilegeRequest, PrivilegeRequestStatus
from licensing_api.repo.qualifying_license import LicenseStatus, QualifyingLicense
from licensing_api.repo.sii_report import SiiReport
from licensing_api.repo.state import ProofRequirement, State
from licensing_api.repo.state_contact import EMAIL_LIST_PURPOSES, ContactPurpose, StateContact
from licensing_api.repo.status import LicenseComputedStatus, PrivilegeComputedStatus
from licensing_api.repo.transaction import Transaction, TransactionLineItem, TransactionStatus
from licensing_api.repo.user import User

LIVE_STATES = ('KS', 'OK', 'MO', 'CO')
# What each live state asks a PA to show about its jurisprudence requirement, so the privilege
# application shows an attestation (OK), an upload (MO), and neither (KS, CO).
JURISPRUDENCE_REQUIREMENTS = {
    'OK': ProofRequirement.ATTESTATION,
    'MO': ProofRequirement.PROOF_UPLOAD,
}
# The four outcomes of the v_compact_eligibility view (ML §4.A.8).
ELIGIBILITY_OUTCOMES = ('not_barred', 'barred', 'barred_until', 'bar_ended')
# State staff who sign in through the Cognito mock (engineering/mocks/cognito/users.json):
# each one's email, given name, family name, role, state, and the permissions granted in that state.
STAFF_USERS = (
    ('kansas.staff@demo.example', 'Kim', 'Kansas', 'state_staff', 'KS', ['read_private', 'write']),
    # Signs in to the end-to-end tests of a withdrawal and a rescission. A sign-in code works
    # once, so two tests that sign in as the same user at the same time can refuse each other's
    # code.
    (
        'kansas.reviewer@demo.example',
        'Kay',
        'Kansas',
        'state_staff',
        'KS',
        ['read_private', 'write'],
    ),
    ('kansas.admin@demo.example', 'Kai', 'Kansas', 'state_admin', 'KS', ['read_private', 'admin']),
    (
        'oklahoma.staff@demo.example',
        'Ola',
        'Oklahoma',
        'state_staff',
        'OK',
        ['read_private', 'write'],
    ),
)

# Days before today that the state found each eligible practitioner eligible.
_DECIDED_ELIGIBLE_DAYS_FROM_TODAY = -45


class _HasId(Protocol):
    """Any model whose primary key is a numeric ``id``."""

    @property
    def id(self) -> int | None:
        """The row's primary key, or None before the row is written to the database."""
        ...


def _get_row_id(row: _HasId) -> int:
    """Return the primary key of a row that has been written to the database."""
    assert row.id is not None
    return row.id


class AlreadySeeded(Exception):
    """The demo seed has already run on this database; reset it with ``just infra`` first."""


@dataclass(frozen=True)
class ExpectedStatus:
    """A status the seed set up, which ``tests/test_demo_seed.py`` checks against the database."""

    kind: str  # application, privilege_request, privilege, license, or eligibility
    id: int
    status: str


class _DemoBuilder:
    """Adds demo rows to the database, each with a history row and with dates counted from today.

    ``expected`` collects the status each row should show, for the seed's test to check.
    """

    def __init__(self, session: AsyncSession, ctx: ChangeContext, today: date) -> None:
        self.session = session
        self.ctx = ctx
        self.today = today
        self.expected: list[ExpectedStatus] = []
        self._licenses = 0
        # Each state's first staff member, who records the steps only a state takes, such as a withdrawal.
        self.state_staff: dict[str, int] = {}

    def day_from_today(self, offset: int) -> date:
        """Return the date ``offset`` days after today, or before it when ``offset`` is negative."""
        return add_days(self.today, offset)

    def datetime_from_today(self, offset: int) -> datetime:
        """Return 15:00 UTC on the day ``offset`` days from today."""
        return datetime.combine(self.day_from_today(offset), time(15), tzinfo=timezone.utc)

    def expect_status(self, kind: str, row: _HasId, status: str) -> None:
        """Record that ``row``, a row of the given ``kind``, should show ``status``, for the seed's test to check."""
        self.expected.append(ExpectedStatus(kind, _get_row_id(row), status))

    async def add_with_history[T: SQLModel](self, row: T) -> T:
        """Add ``row`` to the database with the history row that records its creation, and return it."""
        self.session.add(row)
        await history.write_history(self.session, self.ctx, row, before=None)
        return row

    async def add_user(
        self,
        email: str,
        given: str,
        family: str,
        role: str,
        state: str | None = None,
        **grants: list[str],
    ) -> User:
        """Add a user. ``grants`` maps a state code to the permissions the user is granted there."""
        # users.id comes from the database on flush.
        row = User(  # type: ignore[call-arg]
            email=email,
            public_id=None,
            given_name=given,
            family_name=family,
            role=role,
            state_code=state,
            is_active=True,
            permissions=grants,
            created_by=self.ctx.user_id,
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def add_practitioner(
        self, given: str, family: str, state_of_qualifying_license: str | None = None
    ) -> Practitioner:
        """Add a PA named ``given`` ``family``, with their user, whose state of qualifying license is ``state_of_qualifying_license``."""
        user = await self.add_user(
            f'{given}.{family}@demo.example'.lower(), given, family, 'licensee'
        )
        return await self.add_with_history(
            Practitioner(
                user_id=_get_row_id(user),
                current_qualifying_license_state_code=state_of_qualifying_license,
                legal_first_name=given,
                legal_last_name=family,
                date_of_birth=date(1988, 4, 12),
                residence_line1='100 Sample Street',
                residence_city='Sample City',
                residence_region='KS',
                residence_postal_code='66601',
                residence_country_code='US',
                nccpa_certification_number=f'{1000000 + _get_row_id(user)}',
                correspondence_email=user.email,
                created_by=self.ctx.user_id,
            )
        )

    async def add_license(
        self, practitioner: Practitioner, status: LicenseComputedStatus, state: str = 'KS'
    ) -> QualifyingLicense:
        """Add a qualifying license for ``practitioner`` that shows ``status``.

        For ``encumbered``, the caller must also add an adverse action against the license.
        """
        self._licenses += 1
        reported = status if status in set(LicenseStatus) - {LicenseStatus.EXPIRED} else 'active'
        terminated = status == LicenseComputedStatus.TERMINATED
        row = await self.add_with_history(
            QualifyingLicense(
                practitioner_id=_get_row_id(practitioner),
                state_code=state,
                license_number=f'{state}-PA-{self._licenses:05d}',
                state_reported_status=reported,
                status_effective_on=self.day_from_today(-90 if terminated else -700),
                issued_on=self.day_from_today(-700),
                expires_on=self.day_from_today(
                    -60 if status == LicenseComputedStatus.EXPIRED else 400
                ),
                terminated_on=self.day_from_today(-90) if terminated else None,
                is_unrestricted=True,
                verified_by=self.ctx.user_id,
                verified_at=self.datetime_from_today(-30),
                created_by=self.ctx.user_id,
            )
        )
        self.expect_status('license', row, status)
        return row

    async def mark_profile_verified(self, practitioner: Practitioner, state_code: str) -> None:
        """Mark each group of ``practitioner``'s details verified by ``state_code`` on the day that state found them eligible."""
        verified_at = self.datetime_from_today(_DECIDED_ELIGIBLE_DAYS_FROM_TODAY)
        before = history.snapshot_entity(practitioner)
        for group in PROFILE_FIELD_GROUPS:
            setattr(practitioner, f'{group}_verified_by_state', state_code)
            setattr(practitioner, f'{group}_verified_at', verified_at)
        await history.write_history(
            self.session, self.ctx, practitioner, before=before, effective_at=verified_at
        )

    async def add_application(
        self,
        practitioner: Practitioner,
        status: ApplicationStatus,
        license: QualifyingLicense | None = None,
        kind: ApplicationKind = ApplicationKind.INITIAL,
        *,
        asked_again: bool = False,
        past_60_days: bool = False,
    ) -> ParticipationApplication:
        """Add an application for ``practitioner`` in ``status``.

        The application reaches the status one allowed change at a time, each dated when it
        took effect.

        A draft has no history. From the submit on, each step writes the history row the
        routes would, so the dashboard's timeline shows every step. ``asked_again`` adds a
        reply, a resubmit, and a second request to an ``info_requested`` one. ``past_60_days``
        sends it early enough that the state may now withdraw an ``info_requested`` one.
        """
        row = ParticipationApplication(
            practitioner_id=_get_row_id(practitioner),
            kind=kind,
            qualifying_license_state_code=license.state_code if license else 'KS',
            qualifying_license_id=_get_row_id(license) if license else None,
            claimed_license_number=license.license_number if license else None,
            claimed_license_expires_on=license.expires_on if license else None,
            created_by=self.ctx.user_id,
        )
        self.session.add(row)
        await self.session.flush()
        for step, offset, fields in self._application_steps(
            practitioner, status, asked_again, past_60_days
        ):
            before = None if step == ApplicationStatus.SUBMITTED else history.snapshot_entity(row)
            for name, value in {'status': step, **fields}.items():
                setattr(row, name, value)
            # The state withdraws an incomplete application; the system user records every other step.
            ctx = (
                ChangeContext(
                    self.state_staff[row.qualifying_license_state_code], self.ctx.request_id
                )
                if step == ApplicationStatus.WITHDRAWN
                else self.ctx
            )
            await history.write_history(
                self.session,
                ctx,
                row,
                before=before,
                effective_at=self.datetime_from_today(offset),
            )
        if status != ApplicationStatus.DRAFT:
            for attestation in await self.session.scalars(
                select_current_attestations(AttestationAppliesTo.PARTICIPATION)
            ):
                await accept_participation_attestation(
                    self.session, self.ctx, _get_row_id(row), attestation
                )
        self.expect_status('application', row, status)
        return row

    def _application_steps(
        self,
        practitioner: Practitioner,
        status: ApplicationStatus,
        asked_again: bool,
        past_60_days: bool,
    ) -> list[tuple[ApplicationStatus, int, dict[str, Any]]]:
        """Return the status changes that take a draft to ``status``, in order.

        Each is the status it changes to, when it took effect in days from today, and the
        fields it sets.
        """
        if status == ApplicationStatus.DRAFT:
            return []
        # A withdrawn application was sent earlier, so its 60 days ran out before the state withdrew it.
        opened = -75 if past_60_days or status == ApplicationStatus.WITHDRAWN else -60
        submitted = (
            ApplicationStatus.SUBMITTED,
            opened,
            {
                'opened_at': self.datetime_from_today(opened),
                'sworn_name': f'{practitioner.legal_first_name} {practitioner.legal_last_name}',
                'sworn_at': self.datetime_from_today(opened),
            },
        )
        eligible = (
            ApplicationStatus.ELIGIBLE,
            _DECIDED_ELIGIBLE_DAYS_FROM_TODAY,
            {
                'license_verified_at': self.datetime_from_today(-50),
                'license_verified_by': self.ctx.user_id,
                'cbc_completed_on': self.day_from_today(-55),
                'decided_at': self.datetime_from_today(_DECIDED_ELIGIBLE_DAYS_FROM_TODAY),
                'decided_by': self.ctx.user_id,
            },
        )
        after_submit: dict[
            ApplicationStatus, list[tuple[ApplicationStatus, int, dict[str, Any]]]
        ] = {
            ApplicationStatus.SUBMITTED: [],
            ApplicationStatus.INFO_REQUESTED: [
                (
                    ApplicationStatus.INFO_REQUESTED,
                    -20,
                    {'request_note': 'Upload your NCCPA certificate.'},
                )
            ],
            ApplicationStatus.DENIED: [
                (
                    ApplicationStatus.DENIED,
                    -45,
                    {
                        'decided_at': self.datetime_from_today(-45),
                        'decided_by': self.ctx.user_id,
                        'denial_reason_code': 'nccpa_not_current',
                    },
                )
            ],
            ApplicationStatus.WITHDRAWN: [
                (
                    ApplicationStatus.INFO_REQUESTED,
                    -70,
                    {'request_note': 'Upload your NCCPA certificate.'},
                ),
                (ApplicationStatus.WITHDRAWN, -14, {'withdrawn_at': self.datetime_from_today(-14)}),
            ],
            ApplicationStatus.ELIGIBLE: [eligible],
            ApplicationStatus.ELIGIBILITY_WITHDRAWN: [
                eligible,
                (
                    ApplicationStatus.ELIGIBILITY_WITHDRAWN,
                    -10,
                    {
                        'eligibility_withdrawn_at': self.datetime_from_today(-10),
                        'eligibility_withdrawal_reason': 'NCCPA certification lapsed.',
                    },
                ),
            ],
            ApplicationStatus.SUPERSEDED: [
                eligible,
                (ApplicationStatus.SUPERSEDED, -5, {'superseded_at': self.datetime_from_today(-5)}),
            ],
        }
        steps = [submitted, *after_submit[status]]
        if asked_again:
            assert status == ApplicationStatus.INFO_REQUESTED
            steps += [
                (
                    ApplicationStatus.SUBMITTED,
                    -15,
                    {
                        'sworn_at': self.datetime_from_today(-15),
                        'response_note': 'I uploaded my NCCPA certificate.',
                    },
                ),
                (
                    ApplicationStatus.INFO_REQUESTED,
                    -5,
                    {
                        'request_note': 'The certificate is cut off. Upload both pages.',
                        'response_note': None,
                    },
                ),
            ]
        return steps

    async def add_privilege_request(
        self,
        application: ParticipationApplication,
        license: QualifyingLicense,
        remote: str,
        status: PrivilegeRequestStatus,
        ql_expires_on: date | None = None,
    ) -> PrivilegeRequest:
        """Add a privilege request to the state ``remote``, in ``status``, with the PA's sworn statement and the privilege attestations ``remote`` asks for.

        A request records the qualifying license's expiry date at the time it was made.
        ``ql_expires_on`` sets that date; by default it is the license's own.
        """
        practitioner = await self.session.get_one(Practitioner, application.practitioner_id)
        fields: dict[str, Any] = {
            'ql_expires_on_snapshot': ql_expires_on or license.expires_on,
            'sworn_name': f'{practitioner.legal_first_name} {practitioner.legal_last_name}',
            'sworn_at': self.datetime_from_today(-41),
        }
        if status in ('submitted', 'issued', 'denied'):
            fields['submitted_at'] = self.datetime_from_today(-40)
        if status in ('issued', 'denied'):
            fields |= {'decided_at': self.datetime_from_today(-35), 'decided_by': self.ctx.user_id}
        if status == PrivilegeRequestStatus.DENIED:
            fields['denial_reason_code'] = 'jurisprudence_not_met'
        if status == PrivilegeRequestStatus.WITHDRAWN:
            fields['withdrawn_at'] = self.datetime_from_today(-38)
        row = await self.add_with_history(
            PrivilegeRequest(
                participation_application_id=_get_row_id(application),
                practitioner_id=application.practitioner_id,
                remote_state_code=remote,
                qualifying_license_id=_get_row_id(license),
                status=status,
                created_by=self.ctx.user_id,
                **fields,
            )
        )
        self.session.add_all(
            PrivilegeRequestAttestation(
                privilege_request_id=_get_row_id(row),
                attestation_code=attestation.code,
                attestation_version=attestation.version,
                created_by=self.ctx.user_id,
            )
            for attestation in await self.session.scalars(
                select_current_attestations(AttestationAppliesTo.PRIVILEGE)
            )
            if attestation.code != JURISPRUDENCE_ATTESTATION_CODE
            or JURISPRUDENCE_REQUIREMENTS.get(remote) == ProofRequirement.ATTESTATION
        )
        self.expect_status('privilege_request', row, status)
        return row

    async def add_transaction(
        self, requests: Sequence[PrivilegeRequest], status: TransactionStatus
    ) -> Transaction:
        """Add a card payment, in ``status``, of the privilege fees for ``requests``.

        A paid one was started and paid on the day the requests were submitted. An expired
        one was started three days ago and expired a day later, as a Stripe Checkout Session
        does. The line items are the remote state's and the Commission's fees in force on the
        day it started, leaving out a fee of $0.
        """
        started_on = self.day_from_today(-40 if status == TransactionStatus.PAID else -3)
        fees = [
            (request, state_code, amount)
            for request in requests
            for state_code in (request.remote_state_code, None)
            if (
                amount := await get_fee_cents_in_force(
                    self.session,
                    state_code=state_code,
                    fee_type=FeeType.PRIVILEGE,
                    on=started_on,
                )
            )
        ]
        transaction = await self.add_with_history(
            Transaction(
                practitioner_id=requests[0].practitioner_id,
                status=status,
                amount_cents=sum(amount for _, _, amount in fees),
                # A checkout the payment provider never saw, so no event about it ever arrives.
                provider_ref=f'cs_demo_{uuid4().hex}',
                paid_at=self.datetime_from_today(-40) if status == TransactionStatus.PAID else None,
                expired_at=self.datetime_from_today(-2)
                if status == TransactionStatus.EXPIRED
                else None,
                created_at=datetime.combine(started_on, time(14), tzinfo=timezone.utc),
                created_by=self.ctx.user_id,
            )
        )
        await self.session.flush()
        self.session.add_all(
            TransactionLineItem(
                transaction_id=_get_row_id(transaction),
                privilege_request_id=_get_row_id(request),
                state_code=state_code,
                fee_type=FeeType.PRIVILEGE,
                amount_cents=amount,
                created_by=self.ctx.user_id,
            )
            for request, state_code, amount in fees
        )
        self.expect_status('transaction', transaction, status)
        return transaction

    async def add_privilege(
        self,
        request: PrivilegeRequest,
        status: PrivilegeComputedStatus,
        reason: DeactivationReason | None = None,
    ) -> Privilege:
        """Add the privilege that the issued ``request`` granted, showing ``status``.

        ``reason`` is why an ``inactive`` privilege was deactivated. For ``encumbered``, the
        caller must also add an adverse action against the privilege.
        """
        assert request.ql_expires_on_snapshot is not None
        number = await self.session.scalar(
            select(func.next_privilege_number(request.remote_state_code, self.ctx.user_id))
        )
        inactive = status == PrivilegeComputedStatus.INACTIVE
        row = await self.add_with_history(
            Privilege(
                privilege_request_id=_get_row_id(request),
                practitioner_id=request.practitioner_id,
                remote_state_code=request.remote_state_code,
                qualifying_license_id=request.qualifying_license_id,
                privilege_number=str(number),
                issued_at=self.datetime_from_today(-35),
                expires_on=request.ql_expires_on_snapshot,
                administrator_status=AdministratorStatus.INACTIVE
                if inactive
                else AdministratorStatus.ACTIVE,
                deactivation_reason=reason if inactive else None,
                deactivated_at=self.datetime_from_today(-10) if inactive else None,
                created_by=self.ctx.user_id,
            )
        )
        self.expect_status('privilege', row, status)
        return row

    async def add_adverse_action(
        self,
        practitioner: Practitioner,
        reporting: str,
        started: int,
        ended: int | None = None,
        *,
        license: QualifyingLicense | None = None,
        privilege: Privilege | None = None,
    ) -> AdverseAction:
        """Add a suspension that the state ``reporting`` reported against ``license`` or ``privilege``.

        ``started`` and ``ended`` are in days from today. With no ``ended``, the suspension is
        still in force.
        """
        return await self.add_with_history(
            AdverseAction(
                practitioner_id=_get_row_id(practitioner),
                reporting_state_code=reporting,
                against=AdverseActionTarget.PRIVILEGE
                if privilege
                else AdverseActionTarget.QUALIFYING_LICENSE,
                qualifying_license_id=_get_row_id(license) if license else None,
                privilege_id=_get_row_id(privilege) if privilege else None,
                action_type_code='suspension',
                summary='Suspended by board order pending review.',
                ordered_on=self.day_from_today(started),
                effective_from=self.day_from_today(started),
                effective_until=self.day_from_today(ended) if ended is not None else None,
                created_by=self.ctx.user_id,
            )
        )

    async def add_sii_report(
        self, practitioner: Practitioner, reporting: str, *, closed: bool
    ) -> SiiReport:
        """Add a report by the state ``reporting`` that it holds significant investigative information about ``practitioner``."""
        return await self.add_with_history(
            SiiReport(
                practitioner_id=_get_row_id(practitioner),
                reporting_state_code=reporting,
                description='Complaint under investigation by the board.',
                contact_name='Board investigator',
                contact_email=f'investigations@{reporting.lower()}.demo.example',
                determined_on=self.day_from_today(-25),
                closed_at=self.datetime_from_today(-5) if closed else None,
                closed_by=self.ctx.user_id if closed else None,
                created_by=self.ctx.user_id,
            )
        )


async def seed_demo_data(session: AsyncSession) -> list[ExpectedStatus]:
    """Add the demo data in the caller's transaction, and return the status each record should show.

    Raises ``AlreadySeeded`` when the demo data is already in the database.
    """
    first_staff = select(col(User.id)).where(col(User.email) == STAFF_USERS[0][0])
    if await session.scalar(first_staff) is not None:
        raise AlreadySeeded('The demo seed is already loaded; reset with `just infra` first.')
    demo = _DemoBuilder(
        session, await get_system_context(session), await get_compact_today(session)
    )
    await _seed_compact_configuration(demo)
    await _seed_applications(demo)
    await _seed_privileges(demo)
    await _seed_discipline(demo)
    return demo.expected


async def _seed_compact_configuration(demo: _DemoBuilder) -> None:
    """Make the demo states live members of the compact, and add their fees, their contacts, and the staff users."""
    for code in LIVE_STATES:
        state = await demo.session.get_one(State, code)
        before = history.snapshot_entity(state)
        state.is_member, state.member_effective_on, state.is_live = (
            True,
            demo.day_from_today(-365),
            True,
        )
        state.can_be_qualifying_license_state = True
        state.jurisprudence_requirement = JURISPRUDENCE_REQUIREMENTS.get(
            code, ProofRequirement.NONE
        )
        if code == 'OK':
            state.practice_requirements_url = 'https://ok.demo.example/pa-practice'
        state.updated_by = demo.ctx.user_id
        await history.write_history(demo.session, demo.ctx, state, before=before)
        await _seed_fee_and_contacts(demo, state)
    commission_fee = Fee(
        fee_type=FeeType.PARTICIPATION,
        amount_cents=5000,
        effective_from=demo.day_from_today(-365),
        created_by=demo.ctx.user_id,
    )
    await demo.add_with_history(commission_fee)
    for email, given, family, role, state_code, grants in STAFF_USERS:
        user = await demo.add_user(email, given, family, role, state_code, **{state_code: grants})
        if role == 'state_staff':
            demo.state_staff.setdefault(state_code, user.id)


async def _seed_fee_and_contacts(demo: _DemoBuilder, state: State) -> None:
    """Add a live state's privilege fee, email lists, and administrator contact, which its settings pages and notifications read."""
    fee = Fee(
        state_code=state.code,
        fee_type=FeeType.PRIVILEGE,
        amount_cents=10000,
        effective_from=demo.day_from_today(-365),
        created_by=demo.ctx.user_id,
    )
    await demo.add_with_history(fee)
    for purpose in EMAIL_LIST_PURPOSES:
        contact = StateContact(
            state_code=state.code,
            purpose=purpose,
            email=f'{state.code.lower()}-{purpose}@demo.example',
            created_by=demo.ctx.user_id,
        )
        await demo.add_with_history(contact)
    administrator = StateContact(
        state_code=state.code,
        purpose=ContactPurpose.ADMINISTRATOR,
        email=f'{state.code.lower()}-licensing@demo.example',
        name=f'{state.name} Licensing',
        phone='555-0100',
        created_by=demo.ctx.user_id,
    )
    await demo.add_with_history(administrator)


async def _seed_applications(demo: _DemoBuilder) -> None:
    """Add one practitioner for each application status that comes with no privilege, and a license in each license status."""
    active = LicenseComputedStatus.ACTIVE
    dana = await demo.add_practitioner('Dana', 'Draft')
    await demo.add_license(dana, LicenseComputedStatus.EXPIRED)
    await demo.add_application(dana, ApplicationStatus.DRAFT)

    sam = await demo.add_practitioner('Sam', 'Submitted')
    await demo.add_application(
        sam, ApplicationStatus.SUBMITTED, await demo.add_license(sam, active)
    )

    # Rae's application is the one the end-to-end test of a state's review decides
    # (engineering/e2e/tests/eligibility-review.spec.ts), so no other test reads it.
    rae = await demo.add_practitioner('Rae', 'Review')
    await demo.add_application(
        rae, ApplicationStatus.SUBMITTED, await demo.add_license(rae, active)
    )

    ira = await demo.add_practitioner('Ira', 'Info')
    await demo.add_license(ira, LicenseComputedStatus.TERMINATED, 'CO')
    await demo.add_application(
        ira, ApplicationStatus.INFO_REQUESTED, await demo.add_license(ira, active)
    )

    ari = await demo.add_practitioner('Ari', 'Asked-Again')
    await demo.add_application(
        ari, ApplicationStatus.INFO_REQUESTED, await demo.add_license(ari, active), asked_again=True
    )

    # The end-to-end test of a withdrawal withdraws Ines's application
    # (engineering/e2e/tests/withdraw-and-rescind.spec.ts), so no other test reads it.
    ines = await demo.add_practitioner('Ines', 'Incomplete')
    await demo.add_application(
        ines,
        ApplicationStatus.INFO_REQUESTED,
        await demo.add_license(ines, active),
        past_60_days=True,
    )

    dee = await demo.add_practitioner('Dee', 'Denied')
    await demo.add_application(
        dee, ApplicationStatus.DENIED, await demo.add_license(dee, LicenseComputedStatus.INACTIVE)
    )

    wren = await demo.add_practitioner('Wren', 'Withdrawn')
    await demo.add_application(
        wren,
        ApplicationStatus.WITHDRAWN,
        await demo.add_license(wren, LicenseComputedStatus.LAPSED),
    )

    sol = await demo.add_practitioner('Sol', 'Superseded', state_of_qualifying_license='MO')
    await demo.add_application(
        sol, ApplicationStatus.SUPERSEDED, await demo.add_license(sol, active)
    )
    moved = await demo.add_license(sol, active, 'MO')
    await demo.add_application(
        sol, ApplicationStatus.ELIGIBLE, moved, ApplicationKind.CHANGE_QUALIFYING_LICENSE_STATE
    )


async def _seed_privileges(demo: _DemoBuilder) -> None:
    """Add eligible practitioners whose privilege requests and privileges cover every status of each."""
    issued = PrivilegeRequestStatus.ISSUED
    paid = TransactionStatus.PAID
    avery, avery_license, avery_app = await _add_eligible_practitioner(demo, 'Avery', 'Active')
    avery_ok = await demo.add_privilege_request(avery_app, avery_license, 'OK', issued)
    await demo.add_privilege(avery_ok, PrivilegeComputedStatus.ACTIVE)
    avery_mo = await demo.add_privilege_request(
        avery_app, avery_license, 'MO', PrivilegeRequestStatus.SUBMITTED
    )
    await demo.add_transaction([avery_ok, avery_mo], paid)
    # No open checkout is seeded for CO: the payment provider has never seen seeded data,
    # so Avery could not pay for it.
    avery_co = await demo.add_privilege_request(
        avery_app, avery_license, 'CO', PrivilegeRequestStatus.PENDING_PAYMENT
    )
    await demo.add_transaction([avery_co], TransactionStatus.EXPIRED)
    await demo.add_sii_report(avery, 'MO', closed=True)
    demo.expect_status('eligibility', avery, 'not_barred')

    pia, pia_license, pia_app = await _add_eligible_practitioner(demo, 'Pia', 'Expired')
    lapsed = await demo.add_privilege_request(
        pia_app, pia_license, 'OK', issued, ql_expires_on=demo.day_from_today(-30)
    )
    await demo.add_privilege(lapsed, PrivilegeComputedStatus.EXPIRED)
    pia_mo = await demo.add_privilege_request(
        pia_app, pia_license, 'MO', PrivilegeRequestStatus.DENIED
    )
    await demo.add_transaction([lapsed, pia_mo], paid)
    await demo.add_privilege_request(pia_app, pia_license, 'CO', PrivilegeRequestStatus.WITHDRAWN)

    enzo, enzo_license, enzo_app = await _add_eligible_practitioner(demo, 'Enzo', 'Encumbered')
    enzo_ok = await demo.add_privilege_request(enzo_app, enzo_license, 'OK', issued)
    await demo.add_transaction([enzo_ok], paid)
    held = await demo.add_privilege(enzo_ok, PrivilegeComputedStatus.ENCUMBERED)
    await demo.add_adverse_action(enzo, 'OK', -20, privilege=held)
    await demo.add_sii_report(enzo, 'OK', closed=False)

    # The end-to-end test of a rescission rescinds Remy's eligibility
    # (engineering/e2e/tests/withdraw-and-rescind.spec.ts), so no other test reads it.
    remy, remy_license, remy_app = await _add_eligible_practitioner(demo, 'Remy', 'Rescind')
    remy_ok = await demo.add_privilege_request(remy_app, remy_license, 'OK', issued)
    await demo.add_privilege(remy_ok, PrivilegeComputedStatus.ACTIVE)
    remy_mo = await demo.add_privilege_request(
        remy_app, remy_license, 'MO', PrivilegeRequestStatus.SUBMITTED
    )
    await demo.add_transaction([remy_ok, remy_mo], paid)
    await demo.add_privilege_request(
        remy_app, remy_license, 'CO', PrivilegeRequestStatus.PENDING_PAYMENT
    )

    eli = await demo.add_practitioner('Eli', 'Withdrawn-Eligibility')
    eli_license = await demo.add_license(eli, LicenseComputedStatus.ACTIVE)
    eli_app = await demo.add_application(eli, ApplicationStatus.ELIGIBILITY_WITHDRAWN, eli_license)
    eli_ok = await demo.add_privilege_request(eli_app, eli_license, 'OK', issued)
    await demo.add_transaction([eli_ok], paid)
    await demo.add_privilege(
        eli_ok, PrivilegeComputedStatus.INACTIVE, DeactivationReason.ELIGIBILITY_WITHDRAWN
    )


async def _seed_discipline(demo: _DemoBuilder) -> None:
    """Add practitioners with an adverse action against their qualifying license.

    One action is still in force, one ended less than two years ago, so its PA is still
    barred from the compact, and one ended longer ago than that.
    """
    lex, lex_license, lex_app = await _add_eligible_practitioner(
        demo, 'Lex', 'License-Action', LicenseComputedStatus.ENCUMBERED
    )
    await demo.add_adverse_action(lex, 'KS', -15, license=lex_license)
    # The privilege is added already inactive, with the values deactivate_privileges would have
    # set. That function is not called because it emits events, and events send email.
    lex_ok = await demo.add_privilege_request(
        lex_app, lex_license, 'OK', PrivilegeRequestStatus.ISSUED
    )
    await demo.add_transaction([lex_ok], TransactionStatus.PAID)
    await demo.add_privilege(
        lex_ok,
        PrivilegeComputedStatus.INACTIVE,
        DeactivationReason.QUALIFYING_LICENSE_ADVERSE_ACTION,
    )
    demo.expect_status('eligibility', lex, 'barred')

    for given, family, started, ended, outcome in (
        ('Bea', 'Barred-Until', -500, -365, 'barred_until'),
        ('Ned', 'Bar-Ended', -1500, -1100, 'bar_ended'),
    ):
        practitioner = await demo.add_practitioner(given, family)
        license = await demo.add_license(practitioner, LicenseComputedStatus.ACTIVE)
        await demo.add_adverse_action(practitioner, 'KS', started, ended, license=license)
        demo.expect_status('eligibility', practitioner, outcome)


async def _add_eligible_practitioner(
    demo: _DemoBuilder,
    given: str,
    family: str,
    license_status: LicenseComputedStatus = LicenseComputedStatus.ACTIVE,
) -> tuple[Practitioner, QualifyingLicense, ParticipationApplication]:
    """Add a practitioner with a Kansas license in ``license_status`` and an application that Kansas decided eligible."""
    practitioner = await demo.add_practitioner(given, family, state_of_qualifying_license='KS')
    license = await demo.add_license(practitioner, license_status)
    application = await demo.add_application(practitioner, ApplicationStatus.ELIGIBLE, license)
    await demo.mark_profile_verified(practitioner, 'KS')
    return practitioner, license, application


async def _main() -> None:
    engine = create_async_engine(settings.db_url)
    try:
        async with AsyncSession(engine, expire_on_commit=False) as session, session.begin():
            expected = await seed_demo_data(session)
    finally:
        await engine.dispose()
    print(f'Loaded {len(expected)} demo statuses. docs/demo.md lists who to sign in as.')


if __name__ == '__main__':
    asyncio.run(_main())
