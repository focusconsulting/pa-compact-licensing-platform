/** Application fixtures with no test-runner imports, so stories can use them too. */
import type {
  Application,
  Attestation,
  Dashboard,
  State,
} from "src/lib/application";
import type { Profile } from "src/lib/profile";

export const APPLICATION_ID = "3d7e2a91-6b0c-4f58-a2e4-9c1b8f0d5e36";

/** A draft in Kansas with nothing entered past the state. */
export function makeApplication(
  overrides: Partial<Application> = {},
): Application {
  return {
    id: APPLICATION_ID,
    kind: "initial",
    status: "draft",
    qualifying_license_state_code: "KS",
    claimed_license_number: null,
    claimed_license_expires_on: null,
    opened_at: null,
    request_note: null,
    response_note: null,
    response_document: null,
    requested_at: null,
    resubmit_by: null,
    withdrawn_at: null,
    sworn_at: null,
    attestations: [],
    documents: [],
    ...overrides,
  };
}

/** ``fields`` as Kansas verified them on Oct 20, 2026, fixed so that only Kansas changes them. */
export function verifiedByKansas(...fields: string[]): Profile["verified"] {
  return Object.fromEntries(
    fields.map((field) => [
      field,
      {
        state_code: "KS",
        verified_at: "2026-10-20T15:00:00Z",
        pa_can_change: false,
      },
    ]),
  );
}

/** A PA who has registered and entered nothing else. */
export function makeProfile(overrides: Partial<Profile> = {}): Profile {
  return {
    legal_first_name: "Jordan",
    legal_middle_name: null,
    legal_last_name: "Sample",
    name_suffix: null,
    date_of_birth: null,
    residence: null,
    phone: null,
    email: "jordan.sample@example.com",
    npi: null,
    pa_program_name: null,
    pa_program_graduation_year: null,
    nccpa_certification_number: null,
    nccpa_certification_status: null,
    nccpa_certification_expires_on: null,
    other_names: [],
    verified: {},
    ...overrides,
  };
}

/** Jordan Sample, with every detail entered and every group verified by Kansas on Oct 20, 2026. */
export function makeVerifiedProfile(overrides: Partial<Profile> = {}): Profile {
  return makeProfile({
    legal_middle_name: "Lee",
    name_suffix: "Jr.",
    date_of_birth: "1988-03-14",
    residence: {
      line1: "100 Sample Street",
      line2: "Apt 2",
      city: "Sample City",
      region: "KS",
      postal_code: "66601",
      country_code: "US",
    },
    phone: "7855550100",
    pa_program_name: "Sample University PA Program",
    pa_program_graduation_year: 2014,
    nccpa_certification_number: "1234567",
    nccpa_certification_status: "Certified",
    nccpa_certification_expires_on: "2027-12-31",
    other_names: [{ first_name: "Jordan", last_name: "Smith" }],
    verified: verifiedByKansas(
      "legal_last_name",
      "date_of_birth",
      "other_names",
      "pa_program_name",
      "pa_program_graduation_year",
      "nccpa_certification_number",
      "nccpa_certification_status",
      "nccpa_certification_expires_on",
      "residence",
      "phone",
    ),
    ...overrides,
  });
}

function makeState(
  code: string,
  name: string,
  overrides: Partial<State> = {},
): State {
  return {
    code,
    name,
    is_member: true,
    is_live: true,
    practice_requirements_url: null,
    ...overrides,
  };
}

export const STATES: State[] = [
  makeState("KS", "Kansas"),
  makeState("OK", "Oklahoma"),
  makeState("TX", "Texas", { is_member: false, is_live: false }),
];

export const ATTESTATIONS: Attestation[] = [
  {
    code: "nccpa_current",
    version: 1,
    applies_to: "participation",
    text: "I hold a current NCCPA certification.",
  },
  {
    code: "background_check",
    version: 1,
    applies_to: "participation",
    text: "I will submit to a criminal background check within 60 days.",
  },
  {
    code: "truthfulness",
    version: 2,
    applies_to: "participation",
    text: "I swear that the information in this application is true and accurate.",
  },
];

/** A dashboard with only a qualifying license, Kansas's unless given another. */
export function makeDashboardWithLicense(
  qualifyingLicense: Dashboard["qualifying_license"] = {
    state_code: "KS",
    license_number: "PA-000123",
    expires_on: "2027-06-30",
    status: "active",
    verified_at: "2026-10-20T15:00:00Z",
  },
): Dashboard {
  return {
    qualifying_license: qualifyingLicense,
    applications: [],
    privileges: [],
    privilege_requests: [],
    primary_action: {
      kind: "apply_for_privileges",
      available: true,
      reasons: [],
    },
  };
}
