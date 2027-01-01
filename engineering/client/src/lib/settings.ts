import type { components } from "src/api/schema";
import type { CurrentUser } from "src/contexts/CurrentUserContext";
import { api, responseDataOrThrow } from "src/lib/api";
import { ApiError } from "src/lib/apiError";
import { portalFor } from "src/lib/navigation";

export type StateSettings = components["schemas"]["StateSettingsOut"];
export type StateSettingsUpdate = components["schemas"]["StateSettingsIn"];
export type CommissionStateSettingsUpdate =
  components["schemas"]["CommissionStateSettingsIn"];
/** A state's status in the compact: whether it is a member, whether it is live (PAs can choose it), and whether it can be a state of qualifying license. */
export type StateStatus = components["schemas"]["StateStatusOut"];
export type CompactSettings = components["schemas"]["CompactSettingsOut"];
export type MemberContact = components["schemas"]["MemberContactOut"];
export type ProofRequirement = StateSettings["jurisprudence_requirement"];

/** The four proofs a state can ask a PA for, in the order the form asks about them. */
export const PROOF_REQUIREMENT_FIELDS = [
  "jurisprudence_requirement",
  "supervision_agreement_requirement",
  "prescriptive_authority_requirement",
  "other_compliance_requirement",
] as const;

/** What a state can ask a PA to give as each proof: nothing, a ticked statement, or an uploaded document. */
export const PROOF_REQUIREMENT_OPTIONS: ProofRequirement[] = [
  "none",
  "attestation",
  "proof_upload",
];

/** The three lists of addresses that the system emails about a state, in the order the form shows them. */
export const NOTIFICATION_EMAIL_LIST_FIELDS = [
  "applications_emails",
  "privileges_emails",
  "discipline_emails",
] as const;

/** Loads the settings of the state with code `stateCode`. The API allows it only for that state's administrator. */
export const loadStateSettings = (stateCode: string) =>
  responseDataOrThrow(
    api.GET("/api/states/{state_code}/settings", {
      params: { path: { state_code: stateCode } },
    }),
  );

/** Saves `body` as the settings of the state with code `stateCode`, and returns them as saved. The API allows it only for that state's administrator. */
export const saveStateSettings = (
  stateCode: string,
  body: StateSettingsUpdate,
) =>
  responseDataOrThrow(
    api.PUT("/api/states/{state_code}/settings", {
      params: { path: { state_code: stateCode } },
      body,
    }),
  );

/** Loads the Commission's fee and each state's status. */
export const loadCompactSettings = () =>
  responseDataOrThrow(api.GET("/api/commission/settings"));

/** Saves `amountCents` as the Commission's fee per Compact Privilege, from today. */
export const saveCompactFee = (amountCents: number) =>
  responseDataOrThrow(
    api.PUT("/api/commission/fee", { body: { amount_cents: amountCents } }),
  );

/** Loads the settings of the state with code `stateCode`, whichever state it is. The API allows it only for the Commission. */
export const loadStateSettingsAsCommission = (stateCode: string) =>
  responseDataOrThrow(
    api.GET("/api/commission/states/{state_code}", {
      params: { path: { state_code: stateCode } },
    }),
  );

/** Saves `body` as the settings and status of the state with code `stateCode`, whichever state it is. The API allows it only for the Commission. */
export const saveStateSettingsAsCommission = (
  stateCode: string,
  body: CommissionStateSettingsUpdate,
) =>
  responseDataOrThrow(
    api.PUT("/api/commission/states/{state_code}", {
      params: { path: { state_code: stateCode } },
      body,
    }),
  );

/** Makes the member state with code `stateCode` live, which lets PAs choose it. It can't be undone. */
export const makeStateLive = (stateCode: string) =>
  responseDataOrThrow(
    api.POST("/api/commission/states/{state_code}/go-live", {
      params: { path: { state_code: stateCode } },
    }),
  );

/** What the contacts page shows: the directory, or why the user cannot see it. */
export type MemberContactsOutcome =
  | { kind: "loaded"; members: MemberContact[] }
  | { kind: "notMember" }
  | { kind: "notStaff" }
  | { kind: "failed" };

/**
 * Loads every member state's contact for `user`, from the route the user may use: the Commission's for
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

/** Returns `cents` as the dollars the form shows, such as `"100.00"`, or an empty string when there is no amount. */
export function centsToDollars(cents: number | null | undefined): string {
  return cents == null ? "" : (cents / 100).toFixed(2);
}

/**
 * The largest fee the API takes: $100,000.00. It must match the upper limit of `FeeCents` in
 * `engineering/api/licensing_api/routes/state_settings.py`; nothing checks that it does.
 */
export const MAX_FEE_CENTS = 10_000_000;

/** Returns the dollars typed into the form as cents, or null when `dollars` isn't an amount the API takes. */
export function dollarsToCents(dollars: string): number | null {
  // An optional `$`, up to nine digits of dollars, and up to two digits of cents.
  const match = /^\$?\s*(\d{1,9})(?:\.(\d{1,2}))?$/.exec(dollars.trim());
  if (!match) return null;
  const cents =
    Number(match[1]) * 100 + Number((match[2] ?? "0").padEnd(2, "0"));
  return cents <= MAX_FEE_CENTS ? cents : null;
}

/** Returns the comma-separated addresses in `text` as a list, without blanks. */
export function splitEmails(text: string): string[] {
  return text
    .split(",")
    .map((address) => address.trim())
    .filter(Boolean);
}

/** Returns whether each of `addresses` has the shape of an email address. The API checks again. */
export function emailsLookValid(addresses: string[]): boolean {
  return addresses.every((address) =>
    /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(address),
  );
}
