import type {
  PractitionerRecord,
  RecordApplication,
} from "src/lib/practitionerRecord";
import { APPLICATION_ID } from "src/tests/applicationData";
import {
  makeApplicationCase,
  PRACTITIONER_ID,
} from "src/tests/applicationReview";

/** Makes Jordan Sample's application as the PA's record shows it once Kansas found them eligible, unless `overrides` says otherwise. */
export function makeRecordApplication(
  overrides: Partial<RecordApplication> = {},
): RecordApplication {
  const submitted = makeApplicationCase();
  return {
    id: APPLICATION_ID,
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

/** Makes Jordan Sample's record after Kansas found them eligible, with the five history rows of that decision, unless `overrides` says otherwise. */
export function makePractitionerRecord(
  overrides: Partial<PractitionerRecord> = {},
): PractitionerRecord {
  return {
    id: PRACTITIONER_ID,
    name: "Jordan Sample",
    state_of_qualifying_license: "KS",
    application: makeRecordApplication(),
    personal: makeApplicationCase().personal,
    history: [
      {
        happened_at: "2026-10-20T17:00:09Z",
        kind: "email_sent",
        done_by: "PA Compact",
      },
      {
        happened_at: "2026-10-20T17:00:00Z",
        kind: "decided_eligible",
        done_by: "Taylor Sample",
      },
      {
        happened_at: "2026-10-20T17:00:00Z",
        kind: "background_check_recorded",
        done_by: "Taylor Sample",
      },
      {
        happened_at: "2026-10-20T17:00:00Z",
        kind: "requirements_and_license_checked",
        done_by: "Taylor Sample",
      },
      {
        happened_at: "2026-10-14T17:00:00Z",
        kind: "application_submitted",
        done_by: "Jordan Sample",
      },
    ],
    ...overrides,
  };
}

/** Jordan Sample's record after Kansas rescinded their eligibility, with the reason, as Kansas staff see it. Pass `eligibility_withdrawal_reason: null` for the record another state's staff see. */
export function rescindedRecord(
  application: Partial<RecordApplication> = {},
): PractitionerRecord {
  const eligible = makePractitionerRecord();
  return {
    ...eligible,
    application: makeRecordApplication({
      status: "eligibility_withdrawn",
      eligibility_withdrawn_at: "2026-11-02T17:00:00Z",
      eligibility_withdrawal_reason:
        "No longer holds a full and unrestricted license in Kansas.",
      ...application,
    }),
    history: [
      {
        happened_at: "2026-11-02T17:00:09Z",
        kind: "email_sent",
        done_by: "PA Compact",
      },
      {
        happened_at: "2026-11-02T17:00:00Z",
        kind: "eligibility_withdrawn",
        done_by: "Taylor Sample",
      },
      ...eligible.history,
    ],
  };
}
