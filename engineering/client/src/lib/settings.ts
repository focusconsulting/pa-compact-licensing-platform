import type { components } from "src/api/schema";
import type { CurrentUser } from "src/contexts/CurrentUserContext";
import { api, responseDataOrThrow } from "src/lib/api";
import { ApiError } from "src/lib/apiError";
import { portalFor } from "src/lib/navigation";

export type StateSettings = components["schemas"]["StateSettingsOut"];
export type StateSettingsUpdate = components["schemas"]["StateSettingsIn"];
export type CommissionStateSettingsUpdate =
  components["schemas"]["CommissionStateSettingsIn"];
export type StateStatus = components["schemas"]["StateStatusOut"];
export type CompactSettings = components["schemas"]["CompactSettingsOut"];
export type MemberContact = components["schemas"]["MemberContactOut"];
export type ProofRequirement = StateSettings["jurisprudence_requirement"];

/** The four proofs a state can ask a PA for, in the order the form asks about them. */
export const REQUIREMENTS = [
  "jurisprudence_requirement",
  "supervision_agreement_requirement",
  "prescriptive_authority_requirement",
  "other_compliance_requirement",
] as const;

/** What a state can ask for each proof. */
export const PROOF_ANSWERS: ProofRequirement[] = [
  "none",
  "attestation",
  "proof_upload",
];

/** The three email lists, in the order the form shows them. */
export const EMAIL_LISTS = [
  "applications_emails",
  "privileges_emails",
  "discipline_emails",
] as const;

/** The signed-in state administrator's own state's settings. */
export const loadStateSettings = (code: string) =>
  responseDataOrThrow(
    api.GET("/api/states/{state_code}/settings", {
      params: { path: { state_code: code } },
    }),
  );

/** Saves the signed-in state administrator's own state's settings. */
export const saveStateSettings = (code: string, body: StateSettingsUpdate) =>
  responseDataOrThrow(
    api.PUT("/api/states/{state_code}/settings", {
      params: { path: { state_code: code } },
      body,
    }),
  );

/** The Commission's fee and every state's standing. */
export const loadCompactSettings = () =>
  responseDataOrThrow(api.GET("/api/commission/settings"));

/** Saves the Commission's fee per Compact Privilege, from today. */
export const saveCompactFee = (amountCents: number) =>
  responseDataOrThrow(
    api.PUT("/api/commission/fee", { body: { amount_cents: amountCents } }),
  );

/** Any state's settings, for the Commission. */
export const loadAnyStateSettings = (code: string) =>
  responseDataOrThrow(
    api.GET("/api/commission/states/{state_code}", {
      params: { path: { state_code: code } },
    }),
  );

/** Saves any state's settings and standing, for the Commission. */
export const saveAnyStateSettings = (
  code: string,
  body: CommissionStateSettingsUpdate,
) =>
  responseDataOrThrow(
    api.PUT("/api/commission/states/{state_code}", {
      params: { path: { state_code: code } },
      body,
    }),
  );

/** Makes a member state live. It can't be undone. */
export const makeStateLive = (code: string) =>
  responseDataOrThrow(
    api.POST("/api/commission/states/{state_code}/go-live", {
      params: { path: { state_code: code } },
    }),
  );

/** What the contacts page shows: the directory, or why the user cannot see it. */
export type MemberContactsOutcome =
  | { kind: "loaded"; members: MemberContact[] }
  | { kind: "notMember" }
  | { kind: "notStaff" }
  | { kind: "failed" };

/**
 * Every member state's contact, read from the route the user may use: the Commission's for
 * Commission staff, and their own state's for state staff. Anyone else, such as a PA, is not shown
 * it. The API answers 404 to staff whose state is not a member of the compact.
 */
export async function loadMemberContacts(
  user: CurrentUser,
): Promise<MemberContactsOutcome> {
  const portal = portalFor(user.permissions);
  const stateCode = user.state_code;
  if (portal !== "commission" && !(portal === "state" && stateCode)) {
    return { kind: "notStaff" };
  }
  try {
    const members = await responseDataOrThrow(
      portal === "commission"
        ? api.GET("/api/commission/member-contacts")
        : api.GET("/api/states/{state_code}/member-contacts", {
            params: { path: { state_code: stateCode as string } },
          }),
    );
    return { kind: "loaded", members };
  } catch (error) {
    if (error instanceof ApiError && error.code === "NOT_FOUND") {
      return { kind: "notMember" };
    }
    return { kind: "failed" };
  }
}

/** Cents as the dollars the form shows, such as `"100.00"`; empty for none. */
export function centsToDollars(cents: number | null | undefined): string {
  return cents == null ? "" : (cents / 100).toFixed(2);
}

/** The largest fee the API takes: $100,000.00. */
export const MAX_FEE_CENTS = 10_000_000;

/** Dollars typed into the form as cents, or null when it isn't an amount the API takes. */
export function dollarsToCents(dollars: string): number | null {
  const match = /^\$?\s*(\d{1,9})(?:\.(\d{1,2}))?$/.exec(dollars.trim());
  if (!match) return null;
  const cents =
    Number(match[1]) * 100 + Number((match[2] ?? "0").padEnd(2, "0"));
  return cents <= MAX_FEE_CENTS ? cents : null;
}

/** Comma-separated addresses as a list, without blanks. */
export function splitEmails(text: string): string[] {
  return text
    .split(",")
    .map((address) => address.trim())
    .filter(Boolean);
}

/** Whether each address looks like one; the API checks again. */
export function emailsLookValid(addresses: string[]): boolean {
  return addresses.every((address) =>
    /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(address),
  );
}
