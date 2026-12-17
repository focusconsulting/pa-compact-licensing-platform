/** Privilege application fixtures with no test-runner imports, so stories can use them too. */
import type { Attestation, State } from "src/lib/application";
import type { PrivilegeOptions, StateChoice } from "src/lib/privileges";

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
