import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, it, expect } from "vitest";

import status from "src/i18n/en/status.json";
import { PUBLIC_PILL_BY_STATUS, PILL_TONES } from "./status";

// The API's committed document, which CI checks the generated types against.
const { components } = JSON.parse(
  readFileSync(path.resolve(__dirname, "../../../api/openapi.json"), "utf8"),
) as { components: { schemas: Record<string, { enum: string[] }> } };
const enumValuesOf = (schema: string): string[] =>
  components.schemas[schema].enum;

// Labels each status needs: its own, and for a privilege the line shown after its tag, which
// `encumbered` lacks.
// An application also needs `incomplete`, which is not one of the API's statuses: staff see it in
// place of `info_requested` once the PA's time to answer has ended.
const EXPECTED_LABEL_KEYS: Record<keyof typeof status, string[]> = {
  application: [...enumValuesOf("ApplicationStatus"), "incomplete"],
  privilegeRequest: enumValuesOf("PrivilegeRequestStatus"),
  privilege: enumValuesOf("PrivilegeComputedStatus"),
  privilegeQualifier: enumValuesOf("PrivilegeComputedStatus").filter(
    (value) => value !== "encumbered",
  ),
  license: enumValuesOf("LicenseComputedStatus"),
  pill: Object.keys(PILL_TONES),
};

describe.each(Object.entries(EXPECTED_LABEL_KEYS))(
  "%s labels",
  (key, expected) => {
    it("cover every status a tag can show, and nothing else", () => {
      expect(Object.keys(status[key as keyof typeof status]).sort()).toEqual(
        [...expected].sort(),
      );
    });
  },
);

describe("the Active or Inactive tag PAs and the public see", () => {
  it("shows Active only for an active privilege and an active license", () => {
    const statusesShownAsActive = Object.values(PUBLIC_PILL_BY_STATUS).flatMap(
      (pills) =>
        Object.entries(pills)
          .filter(([, pill]) => pill === "active")
          .map(([value]) => value),
    );

    // One for the privilege and one for the license.
    expect(statusesShownAsActive).toEqual(["active", "active"]);
  });
});
