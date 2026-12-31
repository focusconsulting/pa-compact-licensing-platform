"""The core entity tables: the rules the database enforces."""

from datetime import date, datetime, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from licensing_api.repo.history import PractitionerHistory
from licensing_api.repo.participation_application import ApplicationKind, ApplicationStatus
from licensing_api.repo.practitioner import Practitioner, PractitionerSsn
from licensing_api.repo.privilege import AdministratorStatus, DeactivationReason
from licensing_api.repo.privilege_request import PrivilegeRequestStatus
from tests.factories import (
    assert_database_rejects,
    get_system_user_id,
    make_adverse_action,
    make_application,
    make_eligible_application,
    make_issued_privilege,
    make_practitioner,
    make_qualifying_license,
    make_submitted_request,
)

# --- practitioners ---------------------------------------------------------


async def test_a_second_practitioner_for_the_same_user_is_rejected(db_session):
    practitioner = await make_practitioner(db_session)

    await assert_database_rejects(
        db_session,
        'INSERT INTO practitioners (user_id, created_by) VALUES (:user_id, 1)',
        {'user_id': practitioner.user_id},
    )


async def test_marking_identity_fields_verified_without_the_time_is_rejected(db_session):
    # The profile's fields are verified in groups (identity, residence, and so on). A group is
    # verified only when both the verifying state and the time are recorded.
    practitioner = await make_practitioner(db_session)

    await assert_database_rejects(
        db_session,
        "UPDATE practitioners SET identity_verified_by_state = 'KS', updated_by = 1 WHERE id = :id",
        {'id': practitioner.id},
    )


async def test_marking_identity_fields_verified_with_the_state_and_the_time_is_accepted(db_session):
    practitioner = await make_practitioner(db_session)

    await db_session.execute(
        text(
            "UPDATE practitioners SET identity_verified_by_state = 'KS', "
            'identity_verified_at = now(), updated_by = 1 WHERE id = :id'
        ),
        {'id': practitioner.id},
    )
    await db_session.refresh(practitioner)

    assert practitioner.identity_verified_by_state == 'KS'
    assert practitioner.identity_verified_at is not None


async def test_deleting_a_practitioner_who_has_an_application_is_rejected(db_session):
    # Records are never deleted (constitution Principle VI), and the application has no code
    # that deletes one. This checks only that the foreign key refuses the delete.
    practitioner = await make_practitioner(db_session)
    await make_application(db_session, practitioner)

    await assert_database_rejects(
        db_session, 'DELETE FROM practitioners WHERE id = :id', {'id': practitioner.id}
    )


# --- practitioner_ssn ------------------------------------------------------


async def _insert_encrypted_ssn(
    db_session: AsyncSession, practitioner: Practitioner, lookup_hash: bytes
) -> PractitionerSsn:
    """Insert an encrypted SSN for ``practitioner``, found again by ``lookup_hash``."""
    assert practitioner.id is not None
    ssn = PractitionerSsn(
        practitioner_id=practitioner.id,
        ssn_ciphertext=b'ciphertext',
        ssn_key_version=1,
        ssn_lookup_hash=lookup_hash,
        ssn_last4='6789',
        created_by=await get_system_user_id(db_session),
    )
    db_session.add(ssn)
    await db_session.flush()
    return ssn


async def test_a_second_practitioner_with_the_same_ssn_is_rejected(db_session):
    await _insert_encrypted_ssn(db_session, await make_practitioner(db_session), b'same-hash')

    second = await make_practitioner(db_session)
    await assert_database_rejects(
        db_session,
        'INSERT INTO practitioner_ssn (practitioner_id, ssn_ciphertext, ssn_key_version, '
        "ssn_lookup_hash, ssn_last4, created_by) VALUES (:id, 'x', 1, 'same-hash', '6789', 1)",
        {'id': second.id},
    )


async def test_an_ssn_last4_with_a_letter_is_rejected(db_session):
    practitioner = await make_practitioner(db_session)

    await assert_database_rejects(
        db_session,
        'INSERT INTO practitioner_ssn (practitioner_id, ssn_ciphertext, ssn_key_version, '
        "ssn_lookup_hash, ssn_last4, created_by) VALUES (:id, 'x', 1, 'h', '67a9', 1)",
        {'id': practitioner.id},
    )


# --- documents -------------------------------------------------------------


async def test_a_document_with_an_unknown_owner_type_is_rejected(db_session):
    await assert_database_rejects(
        db_session,
        'INSERT INTO documents (owner_type, owner_id, kind, storage_key, file_name, '
        "content_type, size_bytes, created_by) VALUES ('invoice', 1, 'proof', 'k1', 'a.pdf', "
        "'application/pdf', 10, 1)",
    )


# --- qualifying_licenses ---------------------------------------------------


async def test_a_second_license_with_the_same_number_in_the_same_state_is_rejected(db_session):
    practitioner = await make_practitioner(db_session)
    license = await make_qualifying_license(db_session, practitioner, state_code='KS')

    await assert_database_rejects(
        db_session,
        'INSERT INTO qualifying_licenses (state_code, license_number, state_reported_status, '
        "status_effective_on, is_unrestricted, created_by) VALUES ('KS', :number, 'active', "
        "'2024-01-01', TRUE, 1)",
        {'number': license.license_number},
    )


async def test_the_same_license_number_is_allowed_in_another_state(db_session):
    practitioner = await make_practitioner(db_session)
    license = await make_qualifying_license(db_session, practitioner, state_code='KS')

    other = await make_qualifying_license(
        db_session, practitioner, state_code='OK', license_number=license.license_number
    )

    assert (other.state_code, other.license_number) == ('OK', license.license_number)


async def test_a_license_expiring_before_it_was_issued_is_rejected(db_session):
    practitioner = await make_practitioner(db_session)

    with pytest.raises(DBAPIError):
        async with db_session.begin_nested():
            await make_qualifying_license(
                db_session, practitioner, issued_on=date(2025, 1, 1), expires_on=date(2024, 1, 1)
            )


# --- participation_applications --------------------------------------------


async def test_an_eligible_application_with_a_verified_license_and_a_background_check_date_is_accepted(
    db_session,
):
    application = await make_eligible_application(db_session, await make_practitioner(db_session))

    assert application.status == ApplicationStatus.ELIGIBLE


async def test_an_eligible_application_without_a_background_check_date_is_rejected(db_session):
    application = await make_eligible_application(db_session, await make_practitioner(db_session))

    await assert_database_rejects(
        db_session,
        'UPDATE participation_applications SET cbc_completed_on = NULL, updated_by = 1 WHERE id = :id',
        {'id': application.id},
    )


async def test_an_eligible_application_without_a_verified_license_is_rejected(db_session):
    application = await make_eligible_application(db_session, await make_practitioner(db_session))

    await assert_database_rejects(
        db_session,
        'UPDATE participation_applications SET license_verified_at = NULL, '
        'license_verified_by = NULL, updated_by = 1 WHERE id = :id',
        {'id': application.id},
    )


async def test_an_eligible_application_without_a_linked_license_is_rejected(db_session):
    application = await make_eligible_application(db_session, await make_practitioner(db_session))

    await assert_database_rejects(
        db_session,
        'UPDATE participation_applications SET qualifying_license_id = NULL, updated_by = 1 '
        'WHERE id = :id',
        {'id': application.id},
    )


async def test_a_submitted_application_is_rejected_without_an_opened_time_and_accepted_with_one(
    db_session,
):
    application = await make_application(db_session, await make_practitioner(db_session))
    # The sworn statement is given in both statements, so only the opened time differs.
    submit = (
        "UPDATE participation_applications SET status = 'submitted', sworn_name = 'Pat Assistant', "
        'sworn_at = now(), updated_by = 1'
    )

    await assert_database_rejects(db_session, f'{submit} WHERE id = :id', {'id': application.id})

    await db_session.execute(
        text(f'{submit}, opened_at = now() WHERE id = :id'), {'id': application.id}
    )
    await db_session.refresh(application)
    assert application.status == ApplicationStatus.SUBMITTED


async def test_a_denied_application_is_rejected_without_a_reason_and_accepted_with_one(db_session):
    application = await make_eligible_application(db_session, await make_practitioner(db_session))

    await assert_database_rejects(
        db_session,
        "UPDATE participation_applications SET status = 'denied', updated_by = 1 WHERE id = :id",
        {'id': application.id},
    )

    await db_session.execute(
        text(
            "UPDATE participation_applications SET status = 'denied', "
            "denial_reason_code = 'nccpa_not_current', updated_by = 1 WHERE id = :id"
        ),
        {'id': application.id},
    )
    await db_session.refresh(application)
    assert application.status == ApplicationStatus.DENIED


async def test_withdrawing_eligibility_is_rejected_without_both_a_time_and_a_reason_and_accepted_with_both(
    db_session,
):
    application = await make_eligible_application(db_session, await make_practitioner(db_session))

    for columns_given in (
        '',
        ', eligibility_withdrawn_at = now()',
        ", eligibility_withdrawal_reason = 'License lapsed'",
    ):
        await assert_database_rejects(
            db_session,
            f"UPDATE participation_applications SET status = 'eligibility_withdrawn'{columns_given}, "
            'updated_by = 1 WHERE id = :id',
            {'id': application.id},
        )

    await db_session.execute(
        text(
            "UPDATE participation_applications SET status = 'eligibility_withdrawn', "
            "eligibility_withdrawn_at = now(), eligibility_withdrawal_reason = 'License lapsed', "
            'updated_by = 1 WHERE id = :id'
        ),
        {'id': application.id},
    )
    await db_session.refresh(application)
    assert application.status == ApplicationStatus.ELIGIBILITY_WITHDRAWN


async def test_a_second_open_application_for_the_same_practitioner_is_rejected(db_session):
    practitioner = await make_practitioner(db_session)
    await make_application(db_session, practitioner)

    await assert_database_rejects(
        db_session,
        'INSERT INTO participation_applications (practitioner_id, qualifying_license_state_code, created_by) '
        "VALUES (:id, 'KS', 1)",
        {'id': practitioner.id},
    )


async def test_a_change_of_state_application_is_accepted_while_another_application_is_eligible(
    db_session,
):
    # A practitioner may have one open application (draft, submitted, or information requested).
    # An eligible application is decided, not open, so a new application may be started.
    practitioner = await make_practitioner(db_session)
    await make_eligible_application(db_session, practitioner)

    change = await make_application(
        db_session, practitioner, kind=ApplicationKind.CHANGE_QUALIFYING_LICENSE_STATE
    )

    assert change.status == ApplicationStatus.DRAFT


# --- privilege_requests ----------------------------------------------------


async def test_a_submitted_privilege_request_without_the_license_expiry_date_is_rejected(
    db_session,
):
    # ql_expires_on_snapshot is the qualifying license's expiry date when the request was made.
    application = await make_eligible_application(db_session, await make_practitioner(db_session))
    request = await make_submitted_request(db_session, application)

    await assert_database_rejects(
        db_session,
        'UPDATE privilege_requests SET ql_expires_on_snapshot = NULL, updated_by = 1 WHERE id = :id',
        {'id': request.id},
    )


async def test_a_second_open_request_to_the_same_remote_state_is_rejected(db_session):
    application = await make_eligible_application(db_session, await make_practitioner(db_session))
    await make_submitted_request(db_session, application, remote_state_code='OK')

    await assert_database_rejects(
        db_session,
        'INSERT INTO privilege_requests (participation_application_id, practitioner_id, '
        "remote_state_code, qualifying_license_id, created_by) VALUES (:app, :pa, 'OK', :ql, 1)",
        {
            'app': application.id,
            'pa': application.practitioner_id,
            'ql': application.qualifying_license_id,
        },
    )


async def test_a_second_open_request_to_a_different_remote_state_is_accepted(db_session):
    application = await make_eligible_application(db_session, await make_practitioner(db_session))
    await make_submitted_request(db_session, application, remote_state_code='OK')

    other = await make_submitted_request(db_session, application, remote_state_code='NE')

    assert other.remote_state_code == 'NE'


async def test_a_denied_privilege_request_is_rejected_without_a_reason_and_accepted_with_one(
    db_session,
):
    application = await make_eligible_application(db_session, await make_practitioner(db_session))
    request = await make_submitted_request(db_session, application)

    await assert_database_rejects(
        db_session,
        "UPDATE privilege_requests SET status = 'denied', decided_at = now(), decided_by = 1, "
        'updated_by = 1 WHERE id = :id',
        {'id': request.id},
    )

    await db_session.execute(
        text(
            "UPDATE privilege_requests SET status = 'denied', decided_at = now(), decided_by = 1, "
            "denial_reason_code = 'jurisprudence_not_met', updated_by = 1 WHERE id = :id"
        ),
        {'id': request.id},
    )
    await db_session.refresh(request)
    assert request.status == PrivilegeRequestStatus.DENIED


# --- privileges ------------------------------------------------------------


@pytest.mark.parametrize(
    'columns_given',
    [
        '',
        ", deactivation_reason = 'commission_deactivated'",
        ', deactivated_at = now()',
    ],
    ids=['neither', 'reason-without-time', 'time-without-reason'],
)
async def test_deactivating_a_privilege_without_both_a_reason_and_a_time_is_rejected(
    db_session, columns_given
):
    privilege = await make_issued_privilege(db_session)

    await assert_database_rejects(
        db_session,
        f"UPDATE privileges SET administrator_status = 'inactive'{columns_given}, updated_by = 1 "
        'WHERE id = :id',
        {'id': privilege.id},
    )


async def test_deactivating_a_privilege_with_a_reason_and_a_time_is_accepted(db_session):
    privilege = await make_issued_privilege(db_session)

    await db_session.execute(
        text(
            "UPDATE privileges SET administrator_status = 'inactive', "
            "deactivation_reason = 'commission_deactivated', deactivated_at = now(), "
            'updated_by = 1 WHERE id = :id'
        ),
        {'id': privilege.id},
    )
    await db_session.refresh(privilege)

    assert (privilege.administrator_status, privilege.deactivation_reason) == (
        AdministratorStatus.INACTIVE,
        DeactivationReason.COMMISSION_DEACTIVATED,
    )


async def test_an_unknown_deactivation_reason_is_rejected(db_session):
    privilege = await make_issued_privilege(db_session)

    await assert_database_rejects(
        db_session,
        "UPDATE privileges SET administrator_status = 'inactive', deactivation_reason = 'expired', "
        'deactivated_at = now(), updated_by = 1 WHERE id = :id',
        {'id': privilege.id},
    )


async def test_a_duplicate_privilege_number_is_rejected(db_session):
    privilege = await make_issued_privilege(db_session)
    other = await make_issued_privilege(db_session)

    await assert_database_rejects(
        db_session,
        'UPDATE privileges SET privilege_number = :number, updated_by = 1 WHERE id = :id',
        {'number': privilege.privilege_number, 'id': other.id},
    )


# --- adverse_actions and sii_reports ---------------------------------------


async def test_an_adverse_action_with_neither_a_summary_nor_an_order_is_rejected(db_session):
    action = await make_adverse_action(
        db_session, await make_issued_privilege(db_session), summary='Suspended pending review.'
    )

    await assert_database_rejects(
        db_session,
        'UPDATE adverse_actions SET summary = NULL, updated_by = 1 WHERE id = :id',
        {'id': action.id},
    )


async def test_an_adverse_action_with_an_order_and_no_summary_is_accepted(db_session):
    action = await make_adverse_action(db_session, await make_issued_privilege(db_session))
    order_document_id = await db_session.scalar(
        text(
            'INSERT INTO documents (kind, storage_key, file_name, content_type, size_bytes, '
            "created_by) VALUES ('order', 'k-order', 'order.pdf', 'application/pdf', 10, 1) "
            'RETURNING id'
        )
    )

    await db_session.execute(
        text(
            'UPDATE adverse_actions SET summary = NULL, order_document_id = :document_id, '
            'updated_by = 1 WHERE id = :id'
        ),
        {'document_id': order_document_id, 'id': action.id},
    )
    await db_session.refresh(action)

    assert (action.summary, action.order_document_id) == (None, order_document_id)


async def test_an_adverse_action_against_a_license_that_names_a_privilege_is_rejected(db_session):
    # An action names a privilege when it is against a privilege, and a license when it is
    # against a license. This one names a privilege, so it cannot be changed to be against a license.
    action = await make_adverse_action(db_session, await make_issued_privilege(db_session))

    await assert_database_rejects(
        db_session,
        "UPDATE adverse_actions SET against = 'qualifying_license', updated_by = 1 WHERE id = :id",
        {'id': action.id},
    )


async def test_an_adverse_action_ending_before_it_starts_is_rejected(db_session):
    action = await make_adverse_action(
        db_session, await make_issued_privilege(db_session), effective_from=date(2026, 7, 1)
    )

    await assert_database_rejects(
        db_session,
        "UPDATE adverse_actions SET effective_until = '2026-06-30', updated_by = 1 WHERE id = :id",
        {'id': action.id},
    )


async def test_an_adverse_action_with_an_unknown_npdb_category_is_rejected(db_session):
    # An NPDB category is one of the National Practitioner Data Bank's codes for the basis of an action.
    action = await make_adverse_action(db_session, await make_issued_privilege(db_session))

    await assert_database_rejects(
        db_session,
        'INSERT INTO adverse_action_npdb_categories (adverse_action_id, npdb_category_code, '
        "created_by) VALUES (:id, 'unknown', 1)",
        {'id': action.id},
    )


async def test_an_sii_report_is_rejected_with_neither_a_contact_email_nor_a_phone_and_accepted_with_either(
    db_session,
):
    # An SII report is a state's report of significant investigative information about a PA.
    practitioner = await make_practitioner(db_session)
    insert = (
        'INSERT INTO sii_reports (practitioner_id, reporting_state_code, description, '
        'contact_name, determined_on, created_by, contact_email, contact_phone) '
        "VALUES (:id, 'KS', 'Under review', 'Board', '2026-07-01', 1, :email, :phone) "
        'RETURNING contact_email, contact_phone'
    )

    await assert_database_rejects(
        db_session, insert, {'id': practitioner.id, 'email': None, 'phone': None}
    )

    for email, phone in [('board@example.gov', None), (None, '785-555-0100')]:
        result = await db_session.execute(
            text(insert), {'id': practitioner.id, 'email': email, 'phone': phone}
        )
        assert result.one() == (email, phone)


# --- history ---------------------------------------------------------------


async def test_updating_or_deleting_a_history_row_is_rejected(db_session):
    practitioner = await make_practitioner(db_session)
    assert practitioner.id is not None
    entry = PractitionerHistory(
        entity_id=practitioner.id,
        changed_by=await get_system_user_id(db_session),
        updated={'legal_last_name': 'Assistant'},
    )
    db_session.add(entry)
    await db_session.flush()

    await assert_database_rejects(
        db_session,
        "UPDATE practitioners_history SET updated = '{}'::jsonb WHERE id = :id",
        {'id': entry.id},
    )
    await assert_database_rejects(
        db_session, 'DELETE FROM practitioners_history WHERE id = :id', {'id': entry.id}
    )


async def test_every_history_table_has_the_append_only_trigger(db_session):
    # The trigger is what rejects the update and delete in the test above. A history table
    # added without it would be listed here.
    result = await db_session.execute(
        text(
            "SELECT c.relname FROM pg_class c WHERE c.relkind = 'r' "
            "AND c.relnamespace = 'public'::regnamespace AND c.relname LIKE '%\\_history' "
            'AND NOT EXISTS (SELECT 1 FROM pg_trigger t WHERE t.tgrelid = c.oid '
            "AND t.tgname = 'trg_' || c.relname || '_append_only')"
        )
    )

    assert list(result.scalars()) == []


async def test_every_table_with_audit_columns_has_the_trigger_that_fills_them(db_session):
    # The audit columns are created_at, created_by, updated_at, and updated_by. The trigger
    # sets updated_at on every change.
    result = await db_session.execute(
        text(
            'SELECT c.table_name FROM information_schema.columns c '
            "WHERE c.table_schema = 'public' AND c.column_name = 'updated_by' "
            'AND NOT EXISTS (SELECT 1 FROM pg_trigger t '
            "WHERE t.tgrelid = ('public.' || c.table_name)::regclass "
            "AND t.tgname = 'trg_' || c.table_name || '_audit_columns')"
        )
    )

    assert list(result.scalars()) == []


# --- applications, documents, fees, and privilege numbers ------------------


async def test_a_draft_application_stores_the_claimed_license_without_a_linked_license(db_session):
    application = await make_application(
        db_session,
        await make_practitioner(db_session),
        claimed_license_number='KS-12345',
        claimed_license_expires_on=date(2027, 12, 31),
    )

    assert (
        application.qualifying_license_id,
        application.claimed_license_number,
        application.claimed_license_expires_on,
    ) == (None, 'KS-12345', date(2027, 12, 31))


async def test_a_second_eligible_application_for_the_same_practitioner_is_rejected(db_session):
    practitioner = await make_practitioner(db_session)
    await make_eligible_application(db_session, practitioner)

    with pytest.raises(DBAPIError):
        async with db_session.begin_nested():
            await make_eligible_application(
                db_session,
                practitioner,
                kind=ApplicationKind.CHANGE_QUALIFYING_LICENSE_STATE,
                qualifying_license_state_code='OK',
            )


async def test_a_change_of_state_application_is_accepted_as_eligible_once_the_first_is_superseded(
    db_session,
):
    practitioner = await make_practitioner(db_session)
    old = await make_eligible_application(db_session, practitioner)
    old.status = ApplicationStatus.SUPERSEDED
    old.superseded_at = datetime(2026, 9, 1, tzinfo=timezone.utc)
    old.updated_by = old.created_by
    await db_session.flush()

    new = await make_eligible_application(
        db_session,
        practitioner,
        kind=ApplicationKind.CHANGE_QUALIFYING_LICENSE_STATE,
        qualifying_license_state_code='OK',
    )

    assert new.status == ApplicationStatus.ELIGIBLE


async def test_a_superseded_application_is_rejected_without_the_time_it_was_superseded_and_accepted_with_it(
    db_session,
):
    application = await make_eligible_application(db_session, await make_practitioner(db_session))

    await assert_database_rejects(
        db_session,
        "UPDATE participation_applications SET status = 'superseded', updated_by = 1 WHERE id = :id",
        {'id': application.id},
    )

    await db_session.execute(
        text(
            "UPDATE participation_applications SET status = 'superseded', superseded_at = now(), "
            'updated_by = 1 WHERE id = :id'
        ),
        {'id': application.id},
    )
    await db_session.refresh(application)
    assert application.status == ApplicationStatus.SUPERSEDED


_INSERT_DOCUMENT_WITH_OWNER = (
    'INSERT INTO documents (owner_type, owner_id, owner_key, kind, storage_key, file_name, '
    "content_type, size_bytes, created_by) VALUES (:type, :id, :key, 'proof', 'k-owner', "
    "'a.pdf', 'application/pdf', 10, 1) RETURNING owner_type, owner_id, owner_key"
)


@pytest.mark.parametrize(
    ('owner_type', 'owner_id', 'owner_key'),
    [
        # A document is uploaded before the record it belongs to exists, so it starts with no owner.
        (None, None, None),
        ('adverse_action', 1, None),
        ('state', None, 'KS'),
    ],
    ids=['no-owner-yet', 'owner-named-by-id', 'state-named-by-code'],
)
async def test_a_document_is_accepted_with_no_owner_or_a_complete_one(
    db_session, owner_type, owner_id, owner_key
):
    result = await db_session.execute(
        text(_INSERT_DOCUMENT_WITH_OWNER), {'type': owner_type, 'id': owner_id, 'key': owner_key}
    )

    assert result.one() == (owner_type, owner_id, owner_key)


@pytest.mark.parametrize(
    ('owner_type', 'owner_id', 'owner_key'),
    [('adverse_action', None, None), (None, 1, None)],
    ids=['owner-type-without-an-owner', 'owner-without-a-type'],
)
async def test_a_document_with_only_part_of_an_owner_is_rejected(
    db_session, owner_type, owner_id, owner_key
):
    await assert_database_rejects(
        db_session,
        _INSERT_DOCUMENT_WITH_OWNER,
        {'type': owner_type, 'id': owner_id, 'key': owner_key},
    )


@pytest.mark.parametrize(
    ('owner_type', 'owner_id', 'owner_key'),
    [('state', 1, None), ('adverse_action', None, 'KS')],
    ids=['state-named-by-id', 'adverse-action-named-by-code'],
)
async def test_a_document_owner_named_the_wrong_way_is_rejected(
    db_session, owner_type, owner_id, owner_key
):
    # A state has no numeric id, so a document names it by its code. Every other owner is named by id.
    await assert_database_rejects(
        db_session,
        _INSERT_DOCUMENT_WITH_OWNER,
        {'type': owner_type, 'id': owner_id, 'key': owner_key},
    )


_INSERT_FEE = (
    'INSERT INTO fees (state_code, fee_type, amount_cents, effective_from, created_by) '
    "VALUES (:state, :type, :amount_cents, '2026-10-01', 1)"
)


async def test_a_second_fee_for_the_same_state_type_and_start_date_is_rejected(db_session):
    fee = {'state': 'KS', 'type': 'privilege', 'amount_cents': 5000}
    await db_session.execute(text(_INSERT_FEE), fee)

    await assert_database_rejects(db_session, _INSERT_FEE, fee)


async def test_a_second_commission_fee_for_the_same_type_and_start_date_is_rejected(db_session):
    # The Commission's own fee has no state. Two rows with no state still count as the same fee.
    fee = {'state': None, 'type': 'privilege', 'amount_cents': 5000}
    await db_session.execute(text(_INSERT_FEE), fee)

    await assert_database_rejects(db_session, _INSERT_FEE, fee)


async def test_a_negative_fee_is_rejected(db_session):
    await assert_database_rejects(
        db_session, _INSERT_FEE, {'state': 'KS', 'type': 'privilege', 'amount_cents': -1}
    )


async def test_a_fee_of_an_unknown_type_is_rejected(db_session):
    await assert_database_rejects(
        db_session, _INSERT_FEE, {'state': 'KS', 'type': 'late_fee', 'amount_cents': 100}
    )


async def _fetch_next_privilege_number(db_session: AsyncSession, state_code: str) -> str:
    """Call the database's ``next_privilege_number`` function for ``state_code``, as user 1, and return the number it gives."""
    result = await db_session.execute(
        text('SELECT next_privilege_number(:state, 1)'), {'state': state_code}
    )
    return result.scalar_one()


async def test_next_privilege_number_counts_up_separately_for_each_state(db_session):
    first_ks = await _fetch_next_privilege_number(db_session, 'KS')
    first_ok = await _fetch_next_privilege_number(db_session, 'OK')
    second_ks = await _fetch_next_privilege_number(db_session, 'KS')

    assert (first_ks, first_ok, second_ks) == ('PA-KS-000001', 'PA-OK-000001', 'PA-KS-000002')


async def test_next_privilege_number_after_999999_has_seven_digits(db_session):
    await _fetch_next_privilege_number(db_session, 'KS')
    await db_session.execute(
        text("UPDATE privilege_number_sequences SET last_number = 999999 WHERE state_code = 'KS'")
    )

    assert await _fetch_next_privilege_number(db_session, 'KS') == 'PA-KS-1000000'
