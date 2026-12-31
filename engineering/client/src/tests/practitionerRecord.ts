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
