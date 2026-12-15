import type { ApplicationRow } from "src/lib/applicationReview";

/** A submitted application in a state's list: Jordan Sample's, received six days ago. */
export function applicationRow(
  overrides: Partial<ApplicationRow> = {},
): ApplicationRow {
  return {
    id: "3d7e2a91-6b0c-4f58-a2e4-9c1b8f0d5e36",
    practitioner_id: "5f2c8e1a-7b3d-4c9e-8a1f-2d6b4e9c0a37",
    name: "Jordan Sample",
    status: "submitted",
    opened_at: "2026-10-14T17:00:00Z",
    age_days: 6,
    requested_at: null,
    resubmit_by: null,
    days_left: null,
    decided_at: null,
    ...overrides,
  };
}

/** The same application once the state has asked the PA for more information. */
export const WAITING_ON_THE_PA = applicationRow({
  status: "info_requested",
  age_days: 5,
  requested_at: "2026-10-19T17:00:00Z",
  resubmit_by: "2026-12-13",
  days_left: 55,
});

/** One page of a state's list, as the API answers: `total` defaults to the number of rows. */
export function listResponse(rows: ApplicationRow[], total = rows.length) {
  return Response.json({
    data: rows,
    page: { number: 1, size: 100, total },
  });
}
