/** Privilege application fixtures with no test-runner imports, so stories can use them too. */
import type { Attestation, State } from "src/lib/application";
import type {
  AwaitingPayment,
  Payment,
  PrivilegeOptions,
  StateChoice,
} from "src/lib/privileges";

function liveState(code: string, name: string): State {
  return {
    code,
    name,
    is_member: true,
    is_live: true,
    practice_requirements_url: null,
  };
}

/** Every state the privilege fixtures name. */
export const PRIVILEGE_STATES: State[] = [
  liveState("KS", "Kansas"),
  liveState("OK", "Oklahoma"),
  liveState("MO", "Missouri"),
  liveState("CO", "Colorado"),
  liveState("NE", "Nebraska"),
  { ...liveState("TX", "Texas"), is_live: false },
];

/** Missouri asks for an uploaded proof, and its fee is $125. */
export const MISSOURI: StateChoice = {
  code: "MO",
  name: "Missouri",
  privilege_fee_cents: 12_500,
  administrative_fee_cents: 1_000,
  jurisprudence_requirement: "proof_upload",
  practice_requirements_url: null,
};

/** Nebraska asks for nothing about jurisprudence, and its fee is $80. */
export const NEBRASKA: StateChoice = {
  code: "NE",
  name: "Nebraska",
  privilege_fee_cents: 8_000,
  administrative_fee_cents: 1_000,
  jurisprudence_requirement: "none",
  practice_requirements_url: null,
};

/** Oklahoma asks for the jurisprudence attestation, and its fee is $100. */
export const OKLAHOMA: StateChoice = {
  code: "OK",
  name: "Oklahoma",
  privilege_fee_cents: 10_000,
  administrative_fee_cents: 1_000,
  jurisprudence_requirement: "attestation",
  practice_requirements_url: "https://ok.example/pa-practice",
};

/** A PA with a Kansas license found eligible on Oct 20, 2026, who applied to Colorado and can choose Missouri, Nebraska, and Oklahoma. Texas is not open. */
export function makeOptions(
  overrides: Partial<PrivilegeOptions> = {},
): PrivilegeOptions {
  return {
    eligible_since: "2026-10-20T15:00:00Z",
    qualifying_license_state_code: "KS",
    qualifying_license_expires_on: "2027-06-30",
    states: [MISSOURI, NEBRASKA, OKLAHOMA],
    held_or_applied_to: ["CO"],
    not_open: ["TX"],
    max_states: 20,
    ...overrides,
  };
}

/** The current privilege attestations: two every state asks for, and the jurisprudence attestation. */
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

/** Requests awaiting payment in Missouri and Oklahoma, each with its privilege fee and the $10 administrative fee. */
export function makeAwaitingPayment(): AwaitingPayment {
  const requestTo = (state: StateChoice, id: string) => ({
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
      requestTo(MISSOURI, "2c9d1f0e-5b7a-4e8c-9d3f-6a1b2c3d4e5f"),
      requestTo(OKLAHOMA, "8f7e6d5c-4b3a-4c2d-9e1f-0a9b8c7d6e5f"),
    ],
    total_cents: 24_500,
  };
}

/** The PA's payment for Missouri and Oklahoma on Oct 22, 2026. */
export function makePayment(): Payment {
  return {
    transaction_id: "0d1e2f3a-4b5c-4d6e-8f7a-9b0c1d2e3f4a",
    paid_at: "2026-10-22T16:00:00Z",
    amount_cents: 24_500,
    fees: makeAwaitingPayment().requests.flatMap((request) =>
      request.fees.map((fee) => ({
        ...fee,
        privilege_request_id: request.id,
        remote_state_code: request.remote_state_code,
      })),
    ),
  };
}
