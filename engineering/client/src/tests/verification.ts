import type { Holder, HolderSummary } from "src/lib/verification";

export const HOLDER_ID = "5f0c2d6e-8a41-4b7c-9d13-6e2f4a8b1c90";

const KANSAS = { code: "KS", name: "Kansas" };
const OKLAHOMA = { code: "OK", name: "Oklahoma" };
const MISSOURI = { code: "MO", name: "Missouri" };

/** A search result: Jordan Sample, licensed in Kansas, with privileges in two states. */
export function makeHolderSummary(
  overrides: Partial<HolderSummary> = {},
): HolderSummary {
  return {
    id: HOLDER_ID,
    first_name: "Jordan",
    last_name: "Sample",
    name_suffix: null,
    state_of_qualifying_license: KANSAS,
    privilege_states: [OKLAHOMA, MISSOURI],
    ...overrides,
  };
}

/** Jordan Sample's public record, with one privilege in each public status. */
export function makeHolder(overrides: Partial<Holder> = {}): Holder {
  return {
    id: HOLDER_ID,
    first_name: "Jordan",
    last_name: "Sample",
    name_suffix: null,
    state_of_qualifying_license: KANSAS,
    privileges: [
      {
        state: OKLAHOMA,
        number: "PA-OK-000001",
        status: "active",
        issued_on: "2026-10-23",
        expires_on: "2027-06-30",
      },
      {
        state: MISSOURI,
        number: "PA-MO-000007",
        status: "expired",
        issued_on: "2025-08-04",
        expires_on: null,
      },
      {
        state: { code: "CO", name: "Colorado" },
        number: "PA-CO-000014",
        status: "inactive",
        issued_on: "2026-07-20",
        expires_on: null,
      },
    ],
    ...overrides,
  };
}

/** One page of search results as the API returns it, 25 to a page. */
export function searchResultsResponse(
  holders: HolderSummary[],
  total = holders.length,
  pageNumber = 1,
) {
  return Response.json({
    data: holders,
    page: { number: pageNumber, size: 25, total },
  });
}
