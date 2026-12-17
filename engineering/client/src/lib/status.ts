import type { components } from "src/api/schema";

type Schemas = components["schemas"];

/** The status type the API documents for each kind of record a status tag shows. Staff also see `incomplete`, for an application whose PA did not send what the state asked for in time. */
export interface StatusByKind {
  application: Schemas["ApplicationStatus"] | "incomplete";
  privilegeRequest: Schemas["PrivilegeRequestStatus"];
  privilege: Schemas["PrivilegeComputedStatus"];
  license: Schemas["LicenseComputedStatus"];
}

export type StatusKind = keyof StatusByKind;

/** A status tag's colour family; `engineering/docs/design/tokens.md` maps each to USWDS colour tokens. */
export type StatusTone = "success" | "info" | "warning" | "error" | "neutral";

/** The short status PAs and the public see on a privilege or license, drawn as a pill-shaped tag. */
export type Pill = "active" | "inactive";

/** Who a status is shown to. Staff see the status the API computes for a privilege or license; PAs and the public see only Active or Inactive. */
export type StatusView = "staff" | "public";

/** The tone of each status. Every status of every kind must have one, so the type check fails when the API adds a status and no tone is added here. */
export const STATUS_TONES: {
  [K in StatusKind]: Record<StatusByKind[K], StatusTone>;
} = {
  application: {
    draft: "neutral",
    submitted: "info",
    info_requested: "warning",
    incomplete: "warning",
    eligible: "success",
    denied: "error",
    withdrawn: "neutral",
    eligibility_withdrawn: "error",
    superseded: "neutral",
  },
  privilegeRequest: {
    pending_payment: "warning",
    submitted: "info",
    issued: "success",
    denied: "error",
    withdrawn: "neutral",
  },
  privilege: {
    active: "success",
    expired: "neutral",
    encumbered: "error",
    inactive: "neutral",
  },
  license: {
    active: "success",
    expired: "neutral",
    lapsed: "neutral",
    inactive: "neutral",
    terminated: "error",
    encumbered: "error",
  },
};

/**
 * Whether PAs and the public see Active or Inactive for each status the API computes. A privilege
 * is active only when it is not expired, not deactivated, and under no discipline that is still
 * in force. Discipline is shown in its own field on the card.
 */
export const PUBLIC_PILL_BY_STATUS: {
  privilege: Record<StatusByKind["privilege"], Pill>;
  license: Record<StatusByKind["license"], Pill>;
} = {
  privilege: {
    active: "active",
    expired: "inactive",
    encumbered: "inactive",
    inactive: "inactive",
  },
  license: {
    active: "active",
    expired: "inactive",
    lapsed: "inactive",
    inactive: "inactive",
    terminated: "inactive",
    encumbered: "inactive",
  },
};

export const PILL_TONES: Record<Pill, StatusTone> = {
  active: "success",
  inactive: "neutral",
};
