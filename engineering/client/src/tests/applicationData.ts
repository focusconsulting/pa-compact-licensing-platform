/** Application fixtures with no test-runner imports, so stories can use them too. */
import type {
  Application,
  Attestation,
  Profile,
  State,
} from "src/lib/application";

export const APPLICATION_ID = "3d7e2a91-6b0c-4f58-a2e4-9c1b8f0d5e36";

/** Makes a draft application in Kansas with nothing entered past the state, unless `overrides` says otherwise. */
export function makeApplication(
  overrides: Partial<Application> = {},
): Application {
  return {
    id: APPLICATION_ID,
    kind: "initial",
    status: "draft",
    sql_state_code: "KS",
    claimed_license_number: null,
    claimed_license_expires_on: null,
    opened_at: null,
    request_note: null,
    response_note: null,
    requested_at: null,
    resubmit_by: null,
    withdrawn_at: null,
    sworn_at: null,
    attestations: [],
    documents: [],
    response_document: null,
    ...overrides,
  };
}

/** Makes the record that Kansas verified each of `fields` on Oct 20, 2026, as a profile holds it. */
export function verifiedByKansas(...fields: string[]): Profile["verified"] {
  return Object.fromEntries(
    fields.map((field) => [
      field,
      { state_code: "KS", verified_at: "2026-10-20T15:00:00Z" },
    ]),
  );
}

/** Makes the profile of Jordan Sample, a PA who has registered and entered nothing else, unless `overrides` says otherwise. */
export function makeProfile(overrides: Partial<Profile> = {}): Profile {
  return {
    legal_first_name: "Jordan",
    legal_last_name: "Sample",
    date_of_birth: null,
    residence: null,
    nccpa_certification_number: null,
    other_names: [],
    verified: {},
    ...overrides,
  };
}

/** Makes a member state that is live, unless `overrides` says otherwise. */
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

/** Kansas and Oklahoma, which PAs can apply in, and Texas, which is not a member. */
export const STATES: State[] = [
  makeState("KS", "Kansas"),
  makeState("OK", "Oklahoma"),
  makeState("TX", "Texas", { is_member: false, is_live: false }),
];

/** Three of the statements a PA agrees to when they apply. */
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
