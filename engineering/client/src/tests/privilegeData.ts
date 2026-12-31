/** Privilege application fixtures with no test-runner imports, so stories can use them too. */
import type { Attestation, State } from "src/lib/application";
import type {
  AwaitingPayment,
  Payment,
  PrivilegeOptions,
  StateChoice,
} from "src/lib/privileges";

/** Makes a member state that is live, with the given `code` and `name`. */
function makeLiveState(code: string, name: string): State {
  return {
    code,
    name,
    is_member: true,
    is_live: true,
    practice_requirements_url: null,
  };
}

/** Every state the privilege fixtures name. All are live except Texas. */
export const PRIVILEGE_STATES: State[] = [
  makeLiveState("KS", "Kansas"),
  makeLiveState("OK", "Oklahoma"),
  makeLiveState("MO", "Missouri"),
  makeLiveState("CO", "Colorado"),
  makeLiveState("NE", "Nebraska"),
  { ...makeLiveState("TX", "Texas"), is_live: false },
];

/** What a PA sees when choosing Missouri: it asks for an uploaded proof of its jurisprudence requirement, and its fee is $125. */
export const MISSOURI_STATE_CHOICE: StateChoice = {
  code: "MO",
  name: "Missouri",
  privilege_fee_cents: 12_500,
  administrative_fee_cents: 1_000,
  jurisprudence_requirement: "proof_upload",
  practice_requirements_url: null,
};

/** What a PA sees when choosing Nebraska: it asks for nothing about jurisprudence, and its fee is $80. */
export const NEBRASKA_STATE_CHOICE: StateChoice = {
  code: "NE",
  name: "Nebraska",
  privilege_fee_cents: 8_000,
  administrative_fee_cents: 1_000,
  jurisprudence_requirement: "none",
  practice_requirements_url: null,
};

/** What a PA sees when choosing Oklahoma: it asks for the jurisprudence attestation, and its fee is $100. */
export const OKLAHOMA_STATE_CHOICE: StateChoice = {
  code: "OK",
  name: "Oklahoma",
  privilege_fee_cents: 10_000,
  administrative_fee_cents: 1_000,
  jurisprudence_requirement: "attestation",
  practice_requirements_url: "https://ok.example/pa-practice",
};

/**
 * Makes what a PA can choose when applying for Compact Privileges, unless `overrides` says
 * otherwise: Kansas found the PA eligible on Oct 20, 2026, the PA has applied to Colorado and can
 * choose Missouri, Nebraska, and Oklahoma, and Texas is not open for applications.
 */
export function makePrivilegeOptions(
  overrides: Partial<PrivilegeOptions> = {},
): PrivilegeOptions {
  return {
    eligible_since: "2026-10-20T15:00:00Z",
    qualifying_license_state_code: "KS",
    qualifying_license_expires_on: "2027-06-30",
    states: [
      MISSOURI_STATE_CHOICE,
      NEBRASKA_STATE_CHOICE,
      OKLAHOMA_STATE_CHOICE,
    ],
    held_or_applied_to: ["CO"],
    not_open: ["TX"],
    max_states: 20,
    ...overrides,
  };
}

/** The proof a PA uploaded for Missouri's jurisprudence requirement, as the Choose states page keeps it. */
export const MISSOURI_PROOF = {
  id: "7a1c9e2b-0d3f-4e5a-8b6c-1f2e3d4c5b6a",
  fileName: "mo.pdf",
};

/** The statements a PA accepts when applying for Compact Privileges: two every state asks for, and the jurisprudence attestation. */
export const PRIVILEGE_ATTESTATIONS: Attestation[] = [
  {
    code: "patient_location_compliance",
    version: 1,
    applies_to: "privilege",
    text: "I will comply with the laws of the state where my patient is located.",
  },
  {
    code: "supervision_compliance",
    version: 2,
    applies_to: "privilege",
    text: "I will comply with each remote state's laws on supervision.",
  },
  {
    code: "jurisprudence",
    version: 1,
    applies_to: "privilege",
    text: "If a jurisprudence requirement exists, I will complete it.",
  },
];

/**
 * Makes the PA's applications for Compact Privileges that are not paid for yet: one to Missouri
 * and one to Oklahoma, each with its privilege fee and the $10 administrative fee, $245 in all.
 */
export function makeRequestsAwaitingPayment(): AwaitingPayment {
  const makeRequestToState = (state: StateChoice, id: string) => ({
    id,
    remote_state_code: state.code,
    expires_on: "2027-06-30",
    fees: [
      {
        paid_to_state_code: state.code,
        description: `${state.name} Compact Privilege fee`,
        amount_cents: state.privilege_fee_cents,
      },
      {
        paid_to_state_code: null,
        description: `PA Compact Administrative Fee (${state.name})`,
        amount_cents: state.administrative_fee_cents,
      },
    ],
  });
  return {
    requests: [
      makeRequestToState(
        MISSOURI_STATE_CHOICE,
        "2c9d1f0e-5b7a-4e8c-9d3f-6a1b2c3d4e5f",
      ),
      makeRequestToState(
        OKLAHOMA_STATE_CHOICE,
        "8f7e6d5c-4b3a-4c2d-9e1f-0a9b8c7d6e5f",
      ),
    ],
    total_cents: 24_500,
  };
}

/** Makes the PA's payment of $245 on Oct 22, 2026 for the two applications `makeRequestsAwaitingPayment` makes. */
export function makePayment(): Payment {
  return {
    transaction_id: "0d1e2f3a-4b5c-4d6e-8f7a-9b0c1d2e3f4a",
    paid_at: "2026-10-22T16:00:00Z",
    amount_cents: 24_500,
    fees: makeRequestsAwaitingPayment().requests.flatMap((request) =>
      request.fees.map((fee) => ({
        ...fee,
        privilege_request_id: request.id,
        remote_state_code: request.remote_state_code,
      })),
    ),
  };
}
