"""The attestations catalogue: its seed, its current versions, and what an application accepted."""

import pytest
from sqlalchemy import text
from sqlmodel import col, select

from licensing_api.context import ChangeContext
from licensing_api.repo.attestation import (
    Attestation,
    AttestationAppliesTo,
    ParticipationApplicationAttestation,
    accept_participation,
    current_attestations,
    out_of_date_codes,
)
from tests.factories import assert_rejected, make_application, make_practitioner, system_user_id

# The codes of the statements a PA must accept to apply to participate in the compact.
_PARTICIPATION_STATEMENT_CODES = [
    'service_of_process',
    'no_pending_investigation',
    'background_check',
    'truthfulness',
]


async def _context(session) -> ChangeContext:
    return ChangeContext(await system_user_id(session), 'req-attest')


async def _current_attestations(
    session, applies_to=AttestationAppliesTo.PARTICIPATION
) -> list[Attestation]:
    return list((await session.scalars(current_attestations(applies_to))).all())


async def _add_version(session, code: str, version: int, /, **overrides) -> Attestation:
    original = await session.get(Attestation, (code, 1))
    fields = {
        'code': code,
        'version': version,
        'applies_to': original.applies_to,
        'sort_order': original.sort_order,
        'text': f'{original.text} (reworded)',
        'created_by': await system_user_id(session),
    }
    fields.update(overrides)
    attestation = Attestation(**fields)
    session.add(attestation)
    await session.flush()
    return attestation


async def _application_id(session) -> int:
    application = await make_application(session, await make_practitioner(session))
    assert application.id is not None
    return application.id


async def test_the_seed_asks_for_each_participation_attestation_in_order(db_session):
    assert [
        a.code for a in await _current_attestations(db_session)
    ] == _PARTICIPATION_STATEMENT_CODES


async def test_the_seed_asks_for_supervision_and_prescribing_compliance_on_a_privilege(db_session):
    codes = [
        a.code for a in await _current_attestations(db_session, AttestationAppliesTo.PRIVILEGE)
    ]

    assert codes == ['supervision_compliance', 'prescribing_compliance']


async def test_a_new_version_becomes_current(db_session):
    await _add_version(db_session, 'service_of_process', 2)

    current = {a.code: a.version for a in await _current_attestations(db_session)}

    assert current['service_of_process'] == 2


async def test_a_retired_attestation_is_no_longer_asked_for(db_session):
    attestation = await db_session.get(Attestation, ('background_check', 1))
    attestation.retired_at = attestation.created_at
    await db_session.flush()

    assert 'background_check' not in [a.code for a in await _current_attestations(db_session)]


async def test_a_state_s_own_attestation_is_not_asked_of_every_state(db_session):
    await _add_version(
        db_session,
        'supervision_compliance',
        1,
        code='ks_jurisprudence',
        state_code='KS',
    )

    codes = [
        a.code for a in await _current_attestations(db_session, AttestationAppliesTo.PRIVILEGE)
    ]

    assert 'ks_jurisprudence' not in codes


async def test_only_a_privilege_attestation_belongs_to_one_state(db_session):
    await assert_rejected(
        db_session,
        "UPDATE attestations SET state_code = 'KS' WHERE code = 'truthfulness'",
    )
    await assert_rejected(
        db_session,
        'INSERT INTO attestations (code, version, applies_to, state_code, sort_order, text, created_by) '
        "SELECT 'x', 1, 'participation', 'KS', 1, 'x', id FROM users LIMIT 1",
    )


@pytest.mark.parametrize('column', ['text', 'sort_order', 'applies_to'])
async def test_an_attestation_s_wording_cannot_be_rewritten(db_session, column):
    value = {'text': 'changed', 'sort_order': 9, 'applies_to': 'privilege'}[column]

    await assert_rejected(
        db_session,
        f"UPDATE attestations SET {column} = :value WHERE code = 'truthfulness'",
        {'value': value},
    )


async def test_an_application_with_nothing_accepted_is_out_of_date_on_every_code(db_session):
    # A code is "out of date" when the application has not accepted the current version of its
    # statement: either it never accepted the statement, or it accepted an earlier wording.
    application_id = await _application_id(db_session)

    assert await out_of_date_codes(db_session, application_id) == _PARTICIPATION_STATEMENT_CODES


async def test_accepting_every_current_version_leaves_nothing_out_of_date(db_session):
    application_id = await _application_id(db_session)
    ctx = await _context(db_session)

    for attestation in await _current_attestations(db_session):
        await accept_participation(db_session, ctx, application_id, attestation)

    assert await out_of_date_codes(db_session, application_id) == []


async def test_a_stale_version_is_out_of_date(db_session):
    application_id = await _application_id(db_session)
    ctx = await _context(db_session)
    for attestation in await _current_attestations(db_session):
        await accept_participation(db_session, ctx, application_id, attestation)

    await _add_version(db_session, 'no_pending_investigation', 2)

    assert await out_of_date_codes(db_session, application_id) == ['no_pending_investigation']


async def test_accepting_a_newer_version_keeps_the_older_acceptance(db_session):
    application_id = await _application_id(db_session)
    ctx = await _context(db_session)
    await accept_participation(
        db_session,
        ctx,
        application_id,
        await db_session.get(Attestation, ('service_of_process', 1)),
    )
    await accept_participation(
        db_session, ctx, application_id, await _add_version(db_session, 'service_of_process', 2)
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
    application_id = await _application_id(db_session)
    ctx = await _context(db_session)
    attestation = await db_session.get(Attestation, ('service_of_process', 1))

    await accept_participation(db_session, ctx, application_id, attestation)
    await accept_participation(db_session, ctx, application_id, attestation)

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
    application_id = await _application_id(db_session)
    attestation = await db_session.get(Attestation, ('supervision_compliance', 1))

    with pytest.raises(ValueError, match='not a participation attestation'):
        await accept_participation(
            db_session, await _context(db_session), application_id, attestation
        )


@pytest.mark.parametrize(
    'statement',
    [
        'UPDATE participation_application_attestations SET accepted_at = now()',
        'DELETE FROM participation_application_attestations',
    ],
)
async def test_an_acceptance_is_never_changed_or_removed(db_session, statement):
    application_id = await _application_id(db_session)
    await accept_participation(
        db_session,
        await _context(db_session),
        application_id,
        await db_session.get(Attestation, ('service_of_process', 1)),
    )

    await assert_rejected(db_session, statement)
