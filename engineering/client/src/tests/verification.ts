import type { Holder, HolderSummary } from "src/lib/verification";

/** The ID of Jordan Sample, the PA every fixture here is about. */
export const HOLDER_ID = "5f0c2d6e-8a41-4b7c-9d13-6e2f4a8b1c90";

const KANSAS = { code: "KS", name: "Kansas" };
const OKLAHOMA = { code: "OK", name: "Oklahoma" };
const MISSOURI = { code: "MO", name: "Missouri" };

/** Makes one result of a public search for a PA, unless `overrides` says otherwise: Jordan Sample, licensed in Kansas, with Compact Privileges in Oklahoma and Missouri. */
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

/** Makes Jordan Sample's public record, unless `overrides` says otherwise: licensed in Kansas, with an active Compact Privilege in Oklahoma, an expired one in Missouri, and an inactive one in Colorado. */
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

/** Makes the API's answer for page `pageNumber` of a public search that holds `holders`, 25 to a page. `total` is how many PAs the whole search found, and defaults to the number of `holders`. */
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
