import type {
  CompactSettings,
  MemberContact,
  StateSettings,
  StateStatus,
} from "src/lib/settings";

/** A state's standing; Kansas, a live member that accepts applications to join, unless overridden. */
export function standing(overrides: Partial<StateStatus> = {}): StateStatus {
  return {
    code: "KS",
    name: "Kansas",
    is_member: true,
    member_effective_on: "2026-01-01",
    is_live: true,
    accepts_sql_applications: true,
    sql_applications_note: null,
    ...overrides,
  };
}

/** Kansas's settings, as the API answers them. */
export function stateSettings(
  overrides: Partial<StateSettings> = {},
): StateSettings {
  return {
    status: standing(),
    privilege_fee_cents: 10000,
    jurisprudence_requirement: "attestation",
    supervision_agreement_requirement: "none",
    prescriptive_authority_requirement: "none",
    other_compliance_requirement: "none",
    practice_requirements_url: "https://ks.example/pa-practice",
    applications_emails: ["licensing@ks.example"],
    privileges_emails: ["privileges@ks.example"],
    discipline_emails: ["enforcement@ks.example"],
    administrator: {
      name: "Kai Kansas",
      email: "kai@ks.example",
      phone: "555-0100",
    },
    ...overrides,
  };
}

/** The Commission's settings: a $10.00 fee, three members, and Texas, which isn't one. */
export function compactSettings(
  overrides: Partial<CompactSettings> = {},
): CompactSettings {
  return {
    compact_fee_cents: 1000,
    states: [
      standing(),
      standing({
        code: "NE",
        name: "Nebraska",
        member_effective_on: "2026-03-01",
        is_live: false,
        accepts_sql_applications: false,
      }),
      standing({
        code: "OK",
        name: "Oklahoma",
        accepts_sql_applications: false,
        sql_applications_note: "background check not in place",
      }),
      standing({
        code: "TX",
        name: "Texas",
        is_member: false,
        member_effective_on: null,
        is_live: false,
        accepts_sql_applications: false,
      }),
    ],
    ...overrides,
  };
}

/** The contacts directory: Kansas has a contact, Oklahoma none yet. */
export const MEMBERS: MemberContact[] = [
  {
    state_code: "KS",
    state_name: "Kansas",
    contact: {
      name: "Kai Kansas",
      email: "kai@ks.example",
      phone: "555-0100",
    },
  },
  { state_code: "OK", state_name: "Oklahoma", contact: null },
];
