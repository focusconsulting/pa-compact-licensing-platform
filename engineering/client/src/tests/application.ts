import { screen, within } from "@testing-library/react";
import { expect } from "vitest";

import type {
  Application,
  Attestation,
  Profile,
  State,
} from "src/lib/application";

export const APPLICATION_ID = "3d7e2a91-6b0c-4f58-a2e4-9c1b8f0d5e36";

/** A draft in Kansas with nothing entered past the state. */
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

/** ``fields`` as Kansas verified them on Oct 20, 2026. */
export function verifiedByKansas(...fields: string[]): Profile["verified"] {
  return Object.fromEntries(
    fields.map((field) => [
      field,
      { state_code: "KS", verified_at: "2026-10-20T15:00:00Z" },
    ]),
  );
}

/** A PA who has registered and entered nothing else. */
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

export const STATES: State[] = [
  { code: "KS", name: "Kansas", is_member: true, is_live: true },
  { code: "OK", name: "Oklahoma", is_member: true, is_live: true },
  { code: "TX", name: "Texas", is_member: false, is_live: false },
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

/** Makes the API's answer to a call that succeeded: `{ data }`, with `status`. */
export function successResponse(data: unknown, status = 200) {
  return Response.json({ data }, { status });
}

/** Makes the API's answer to a call it refused: `{ code, details }`, with `status`. */
export function errorResponse(
  code: string,
  status = 409,
  details: string[] = [],
) {
  return Response.json({ code, details }, { status });
}

/** Waits for the error summary, checks that its heading is `heading`, and returns the text of each of its links. */
export async function errorSummaryLinks(heading: string) {
  const summary = await screen.findByRole("alert");
  expect(within(summary).getByRole("heading")).toHaveTextContent(heading);
  return within(summary)
    .getAllByRole("link")
    .map((link) => link.textContent);
}
