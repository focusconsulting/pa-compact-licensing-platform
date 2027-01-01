import type {
  ApplicationCase,
  ApplicationRow,
} from "src/lib/applicationReview";
import { APPLICATION_ID } from "src/tests/applicationData";

/** The ID of Jordan Sample, the PA every fixture here is about. */
export const PRACTITIONER_ID = "5f2c8e1a-7b3d-4c9e-8a1f-2d6b4e9c0a37";

/** Makes a row of a state's list of applications: Jordan Sample's submitted application, received six days ago, unless `overrides` says otherwise. */
export function makeApplicationRow(
  overrides: Partial<ApplicationRow> = {},
): ApplicationRow {
  return {
    id: APPLICATION_ID,
    practitioner_id: PRACTITIONER_ID,
    name: "Jordan Sample",
    status: "submitted",
    opened_at: "2026-10-14T17:00:00Z",
    age_days: 6,
    requested_at: null,
    resubmit_by: null,
    days_left: null,
    is_incomplete: false,
    decided_at: null,
    withdrawn_at: null,
    ...overrides,
  };
}

/** Jordan Sample's row once the state has asked the PA for more information. */
export const APPLICATION_ROW_WAITING_ON_THE_PA = makeApplicationRow({
  status: "info_requested",
  age_days: 5,
  requested_at: "2026-10-19T17:00:00Z",
  resubmit_by: "2026-12-13",
  days_left: 55,
});

/** The same application once the PA's 60 days to answer have ended without an answer. */
export const INCOMPLETE = makeApplicationRow({
  ...APPLICATION_ROW_WAITING_ON_THE_PA,
  age_days: 61,
  days_left: 0,
  is_incomplete: true,
});

/** Makes the API's answer for one page of a state's list of applications that holds `rows`. `total` is how many applications the whole list has, and defaults to the number of rows. */
export function applicationListResponse(
  rows: ApplicationRow[],
  total = rows.length,
) {
  return Response.json({
    data: rows,
    page: { number: 1, size: 100, total },
  });
}

/** Kansas's record of license PA-000123, matching what Jordan gave. */
export const LICENSE_ON_RECORD: NonNullable<
  ApplicationCase["license"]["on_record"]
> = {
  license_number: "PA-000123",
  expires_on: "2027-06-30",
  issued_on: "2021-07-01",
  status: "active",
  is_unrestricted: true,
  source: "manual",
  as_of: "2026-10-12T09:00:00Z",
};

/** A license FSMB reports from Kansas under the number and date Jordan gave. */
export const FSMB_LICENSE: NonNullable<
  ApplicationCase["license"]["fsmb"]
>["licenses"][number] = {
  license_number: "PA-000123",
  license_type: "Full",
  status: "Active",
  issued_on: "2021-07-01",
  expires_on: "2027-06-30",
  reported_on: "2026-09-15",
  number_matches: true,
  expiry_matches: true,
};

/** Makes Jordan Sample's submitted application as its reviewer sees it, unless `overrides` says otherwise: the license is in Kansas's records, and neither NCCPA (which certifies PAs) nor FSMB (which reports state licenses) has been asked. */
export function makeApplicationCase(
  overrides: Partial<ApplicationCase> = {},
): ApplicationCase {
  return {
    ...makeApplicationRow(),
    license: {
      claimed_number: "PA-000123",
      claimed_expires_on: "2027-06-30",
      on_record: LICENSE_ON_RECORD,
      number_matches: true,
      expiry_matches: true,
      on_record_belongs_to_another_pa: false,
      fsmb: null,
    },
    personal: {
      legal_name: "Jordan Alex Sample",
      date_of_birth: "1988-03-14",
      correspondence_email: "jordan@sample-pa.example",
      phone: null,
      residence_line1: "100 Sample Street",
      residence_line2: null,
      residence_city: "Sample City",
      residence_region: "KS",
      residence_postal_code: "66002",
      other_names: [],
      npi: null,
      nccpa_certification_number: "1234567",
      nccpa_certification_status: null,
      nccpa_certification_expires_on: null,
      pa_program_name: "Sample University PA program",
      pa_program_graduation_year: 2015,
      verified: {},
    },
    certification: null,
    statements: [
      {
        code: "truthfulness",
        text: "I swear that the information in this application is true and accurate.",
        accepted_at: "2026-10-14T17:00:00Z",
      },
    ],
    sworn_name: "Jordan Alex Sample",
    sworn_at: "2026-10-14T17:00:00Z",
    information_requests: [],
    earlier_denial: null,
    answer_by_if_asked: "2026-12-13",
    may_review: true,
    may_withdraw: false,
    may_find_eligible: true,
    denial_reasons: [
      {
        code: "nccpa_not_current",
        label: "Does not hold current NCCPA certification",
      },
    ],
    ...overrides,
  };
}

/** Jordan Sample's incomplete application as staff who may withdraw it see it, with the request Jordan did not answer. */
export function incompleteCase(
  overrides: Partial<ApplicationCase> = {},
): ApplicationCase {
  return makeApplicationCase({
    ...INCOMPLETE,
    information_requests: [
      {
        requested_at: "2026-10-19T17:00:00Z",
        asked_by: "Taylor Sample",
        asked_by_caller: true,
        note: "Please send a copy of your current NCCPA certificate.",
        replied_at: null,
        reply: null,
        documents: [],
      },
    ],
    may_review: false,
    may_withdraw: true,
    may_find_eligible: false,
    ...overrides,
  });
}

/** Makes the license part of an application whose license Kansas has no record of, with `license` replacing any of its fields. */
export const makeLicenseNotOnRecord = (
  license: Partial<ApplicationCase["license"]> = {},
): ApplicationCase["license"] => ({
  claimed_number: "PA-000123",
  claimed_expires_on: "2027-06-30",
  on_record: null,
  number_matches: false,
  expiry_matches: false,
  on_record_belongs_to_another_pa: false,
  fsmb: null,
  ...license,
});
