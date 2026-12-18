import type {
  PractitionerRecord,
  RecordApplication,
} from "src/lib/practitionerRecord";
import { applicationCase } from "src/tests/applicationReview";

/** Jordan Sample's application as their record shows it once Kansas found them eligible. */
export function recordApplication(
  overrides: Partial<RecordApplication> = {},
): RecordApplication {
  const submitted = applicationCase();
  return {
    id: "3d7e2a91-6b0c-4f58-a2e4-9c1b8f0d5e36",
    state_code: "KS",
    status: "eligible",
    opened_at: "2026-10-14T17:00:00Z",
    decided_at: "2026-10-20T17:00:00Z",
    decided_by: "Taylor Sample",
    withdrawn_at: null,
    withdrawn_by_state: false,
    eligibility_withdrawn_at: null,
    eligibility_withdrawal_reason: null,
    may_withdraw_eligibility: false,
    background_check_completed_on: "2026-10-19",
    license_number: "PA-000123",
    license_expires_on: "2027-06-30",
    denial_reason: null,
    statements: submitted.statements,
    sworn_name: submitted.sworn_name,
    sworn_at: submitted.sworn_at,
    documents: [],
    ...overrides,
  };
}

/** Jordan Sample's record after Kansas found them eligible, with the five history rows of that decision. */
export function practitionerRecord(
  overrides: Partial<PractitionerRecord> = {},
): PractitionerRecord {
  return {
    id: "5f2c8e1a-7b3d-4c9e-8a1f-2d6b4e9c0a37",
    name: "Jordan Sample",
    state_of_qualifying_license: "KS",
    application: recordApplication(),
    personal: applicationCase().personal,
    history: [
      { at: "2026-10-20T17:00:09Z", what: "email_sent", by: "PA Compact" },
      {
        at: "2026-10-20T17:00:00Z",
        what: "decided_eligible",
        by: "Taylor Sample",
      },
      {
        at: "2026-10-20T17:00:00Z",
        what: "background_check_recorded",
        by: "Taylor Sample",
      },
      {
        at: "2026-10-20T17:00:00Z",
        what: "requirements_and_license_checked",
        by: "Taylor Sample",
      },
      {
        at: "2026-10-14T17:00:00Z",
        what: "application_submitted",
        by: "Jordan Sample",
      },
    ],
    ...overrides,
  };
}

/** Jordan Sample's record after Kansas rescinded their eligibility, with the reason, as Kansas staff see it. Pass `eligibility_withdrawal_reason: null` for the record another state's staff see. */
export function rescindedRecord(
  application: Partial<RecordApplication> = {},
): PractitionerRecord {
  const eligible = practitionerRecord();
  return {
    ...eligible,
    application: recordApplication({
      status: "eligibility_withdrawn",
      eligibility_withdrawn_at: "2026-11-02T17:00:00Z",
      eligibility_withdrawal_reason:
        "No longer holds a full and unrestricted license in Kansas.",
      ...application,
    }),
    history: [
      { at: "2026-11-02T17:00:09Z", what: "email_sent", by: "PA Compact" },
      {
        at: "2026-11-02T17:00:00Z",
        what: "eligibility_withdrawn",
        by: "Taylor Sample",
      },
      ...eligible.history,
    ],
  };
}
