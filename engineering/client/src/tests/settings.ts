import type {
  CompactSettings,
  MemberContact,
  StateSettings,
  StateStatus,
} from "src/lib/settings";

/**
 * Makes a state's status: whether it is a member, is live, and can be a PA's state of qualifying
 * license. It is Kansas, a live member since January 1, 2026, unless `overrides` says otherwise.
 */
export function makeStateStatus(
  overrides: Partial<StateStatus> = {},
): StateStatus {
  return {
    code: "KS",
    name: "Kansas",
    is_member: true,
    member_effective_on: "2026-01-01",
    is_live: true,
    can_be_qualifying_license_state: true,
    can_be_qualifying_license_state_note: null,
    ...overrides,
  };
}

/** Makes Kansas's settings as the API answers them, unless `overrides` says otherwise. */
export function makeStateSettings(
  overrides: Partial<StateSettings> = {},
): StateSettings {
  return {
    status: makeStateStatus(),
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

/** Kansas: a member that is live. */
export const KANSAS_STATUS = makeStateStatus();

/** Nebraska: a member since March 1, 2026 that is ready to go live. */
export const NEBRASKA_STATUS = makeStateStatus({
  code: "NE",
  name: "Nebraska",
  member_effective_on: "2026-03-01",
  is_live: false,
});

/** Oklahoma: a member that can't yet be a state of qualifying license, with a note saying why. */
export const OKLAHOMA_STATUS = makeStateStatus({
  code: "OK",
  name: "Oklahoma",
  is_live: false,
  can_be_qualifying_license_state: false,
  can_be_qualifying_license_state_note: "background check not in place",
});

/** Texas: not a member. */
export const TEXAS_STATUS = makeStateStatus({
  code: "TX",
  name: "Texas",
  is_member: false,
  member_effective_on: null,
  is_live: false,
  can_be_qualifying_license_state: false,
});

/**
 * Makes the Commission's settings, unless `overrides` says otherwise: a $10.00 fee, and the
 * statuses of Kansas, Nebraska, Oklahoma and Texas, in that order.
 */
export function makeCompactSettings(
  overrides: Partial<CompactSettings> = {},
): CompactSettings {
  return {
    compact_fee_cents: 1000,
    states: [KANSAS_STATUS, NEBRASKA_STATUS, OKLAHOMA_STATUS, TEXAS_STATUS],
    ...overrides,
  };
}

/** Two member states with the contact each gives other states: Kansas has one, Oklahoma none yet. */
export const MEMBER_CONTACTS: MemberContact[] = [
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
