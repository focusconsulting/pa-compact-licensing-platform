"""The attestations catalogue: its seed, its current versions, and what an application accepted."""

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.context import ChangeContext
from licensing_api.repo.attestation import (
    Attestation,
    AttestationAppliesTo,
    ParticipationApplicationAttestation,
    accept_participation_attestation,
    get_out_of_date_attestation_codes,
    select_current_attestations,
)
from tests.factories import (
    assert_database_rejects,
    get_system_user_id,
    make_application,
    make_practitioner,
)

# The codes of the statements a PA must accept to apply to participate in the compact.
_PARTICIPATION_STATEMENT_CODES = [
    'service_of_process',
    'no_pending_investigation',
    'background_check',
    'truthfulness',
]


async def _system_change_context(session: AsyncSession) -> ChangeContext:
    return ChangeContext(await get_system_user_id(session), 'req-attest')


async def _current_attestation_codes(
    session: AsyncSession, applies_to: AttestationAppliesTo
) -> list[str]:
    """Return the codes of the statements now asked for on ``applies_to``, in the order asked."""
    return [a.code for a in await _current_attestations(session, applies_to)]


async def _current_attestations(
    session: AsyncSession, applies_to: AttestationAppliesTo
) -> list[Attestation]:
    return list((await session.scalars(select_current_attestations(applies_to))).all())


async def _add_attestation_version(
    session: AsyncSession, code: str, version: int, /, **overrides: str
) -> Attestation:
    """Insert version ``version`` of the statement ``code``, copied from its version 1 with the text reworded.

    ``overrides`` replace any field, so a different ``code`` inserts a new statement.
    """
    original = await session.get_one(Attestation, (code, 1))
    attestation = Attestation(
        code=code,
        version=version,
        applies_to=original.applies_to,
        sort_order=original.sort_order,
        text=f'{original.text} (reworded)',
        created_by=await get_system_user_id(session),
    )
    for name, value in overrides.items():
        setattr(attestation, name, value)
    session.add(attestation)
    await session.flush()
    return attestation


async def _make_draft_application_id(session: AsyncSession) -> int:
    application = await make_application(session, await make_practitioner(session))
    assert application.id is not None
    return application.id


async def test_the_seed_asks_for_each_participation_attestation_in_order(db_session):
    assert (
        await _current_attestation_codes(db_session, AttestationAppliesTo.PARTICIPATION)
        == _PARTICIPATION_STATEMENT_CODES
    )


async def test_the_seed_lists_the_privilege_attestations_in_the_order_the_pa_reads_them(db_session):
    assert await _current_attestation_codes(db_session, AttestationAppliesTo.PRIVILEGE) == [
        'patient_location_compliance',
        'supervision_compliance',
        'prescribing_compliance',
        'adverse_action_self_report',
        'jurisprudence',
    ]


async def test_a_new_version_becomes_current(db_session):
    await _add_attestation_version(db_session, 'service_of_process', 2)

    current = {
        a.code: a.version
        for a in await _current_attestations(db_session, AttestationAppliesTo.PARTICIPATION)
    }

    assert current == {
        'service_of_process': 2,
        'no_pending_investigation': 1,
        'background_check': 1,
        'truthfulness': 1,
    }


async def test_a_retired_attestation_is_no_longer_asked_for(db_session):
    attestation = await db_session.get(Attestation, ('background_check', 1))
    attestation.retired_at = attestation.created_at
    await db_session.flush()

    assert await _current_attestation_codes(db_session, AttestationAppliesTo.PARTICIPATION) == [
        'service_of_process',
        'no_pending_investigation',
        'truthfulness',
    ]


async def test_a_state_s_own_attestation_is_not_asked_of_every_state(db_session):
    # A privilege statement that only Kansas asks for, copied from supervision_compliance.
    await _add_attestation_version(
        db_session,
        'supervision_compliance',
        1,
        code='ks_jurisprudence',
        state_code='KS',
    )

    assert await _current_attestation_codes(db_session, AttestationAppliesTo.PRIVILEGE) == [
        'patient_location_compliance',
        'supervision_compliance',
        'prescribing_compliance',
        'adverse_action_self_report',
        'jurisprudence',
    ]


async def test_a_participation_attestation_for_one_state_is_rejected(db_session):
    await assert_database_rejects(
        db_session,
        "UPDATE attestations SET state_code = 'KS' WHERE code = 'truthfulness'",
    )
    await assert_database_rejects(
        db_session,
        'INSERT INTO attestations (code, version, applies_to, state_code, sort_order, text, created_by) '
        "SELECT 'x', 1, 'participation', 'KS', 1, 'x', id FROM users LIMIT 1",
    )


@pytest.mark.parametrize('column', ['text', 'sort_order', 'applies_to'])
async def test_an_attestation_s_text_order_and_scope_cannot_be_changed(db_session, column):
    # A new wording is a new version, so that an acceptance always points at the text the PA saw.
    value = {'text': 'changed', 'sort_order': 9, 'applies_to': 'privilege'}[column]

    await assert_database_rejects(
        db_session,
        f"UPDATE attestations SET {column} = :value WHERE code = 'truthfulness'",
        {'value': value},
    )


async def test_an_application_with_nothing_accepted_is_out_of_date_on_every_code(db_session):
    # A code is "out of date" when the application has not accepted the current version of its
    # statement: either it never accepted the statement, or it accepted an earlier wording.
    application_id = await _make_draft_application_id(db_session)

    assert (
        await get_out_of_date_attestation_codes(db_session, application_id)
        == _PARTICIPATION_STATEMENT_CODES
    )


async def test_accepting_every_current_version_leaves_nothing_out_of_date(db_session):
    application_id = await _make_draft_application_id(db_session)
    ctx = await _system_change_context(db_session)

    for attestation in await _current_attestations(db_session, AttestationAppliesTo.PARTICIPATION):
        await accept_participation_attestation(db_session, ctx, application_id, attestation)

    assert await get_out_of_date_attestation_codes(db_session, application_id) == []


async def test_a_code_accepted_at_an_earlier_version_is_out_of_date(db_session):
    application_id = await _make_draft_application_id(db_session)
    ctx = await _system_change_context(db_session)
    for attestation in await _current_attestations(db_session, AttestationAppliesTo.PARTICIPATION):
        await accept_participation_attestation(db_session, ctx, application_id, attestation)

    await _add_attestation_version(db_session, 'no_pending_investigation', 2)

    assert await get_out_of_date_attestation_codes(db_session, application_id) == [
        'no_pending_investigation'
    ]


async def test_accepting_a_newer_version_keeps_the_older_acceptance(db_session):
    application_id = await _make_draft_application_id(db_session)
    ctx = await _system_change_context(db_session)
    await accept_participation_attestation(
        db_session,
        ctx,
        application_id,
        await db_session.get(Attestation, ('service_of_process', 1)),
    )
    await accept_participation_attestation(
        db_session,
        ctx,
        application_id,
        await _add_attestation_version(db_session, 'service_of_process', 2),
    )

    versions = (
        await db_session.scalars(
            select(ParticipationApplicationAttestation.attestation_version).where(
                col(ParticipationApplicationAttestation.participation_application_id)
                == application_id
            )
        )
    ).all()

    assert sorted(versions) == [1, 2]


async def test_accepting_the_same_version_twice_records_it_once(db_session):
    application_id = await _make_draft_application_id(db_session)
    ctx = await _system_change_context(db_session)
    attestation = await db_session.get(Attestation, ('service_of_process', 1))

    await accept_participation_attestation(db_session, ctx, application_id, attestation)
    await accept_participation_attestation(db_session, ctx, application_id, attestation)

    count = await db_session.scalar(
        text(
            'SELECT count(*) FROM participation_application_attestations '
            'WHERE participation_application_id = :id'
        ),
        {'id': application_id},
    )
    assert count == 1


async def test_a_privilege_attestation_cannot_be_accepted_on_a_participation_application(
    db_session,
):
    application_id = await _make_draft_application_id(db_session)
    attestation = await db_session.get(Attestation, ('supervision_compliance', 1))

    with pytest.raises(ValueError, match='not a participation attestation'):
        await accept_participation_attestation(
            db_session, await _system_change_context(db_session), application_id, attestation
        )


@pytest.mark.parametrize(
    'statement',
    [
        'UPDATE participation_application_attestations SET accepted_at = now()',
        'DELETE FROM participation_application_attestations',
    ],
    ids=['update', 'delete'],
)
async def test_an_acceptance_is_never_changed_or_removed(db_session, statement):
    application_id = await _make_draft_application_id(db_session)
    await accept_participation_attestation(
        db_session,
        await _system_change_context(db_session),
        application_id,
        await db_session.get(Attestation, ('service_of_process', 1)),
    )

    await assert_database_rejects(db_session, statement)
