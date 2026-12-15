import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { expectNoAxeViolations } from "src/tests/axe";
import LicenseComparisonTable from "./LicenseComparisonTable";

const HEADERS = {
  item: "Item",
  provided: "The PA provided",
  onRecord: "Kansas' record",
  match: "Match",
};

describe("LicenseComparisonTable", () => {
  it("shows each item with what the PA gave, what the record holds, and whether they match", async () => {
    const { container } = render(
      <LicenseComparisonTable
        caption="The license compared with Kansas' record"
        headers={HEADERS}
        matchLabels={{ yes: "Yes", no: "No" }}
        items={[
          {
            label: "License number",
            provided: "PA-000123",
            onRecord: "PA-000123",
            matches: true,
          },
          {
            label: "License expiration date",
            provided: "Jun 30, 2027",
            onRecord: "Jun 30, 2028",
            matches: false,
          },
        ]}
      />,
    );

    const table = screen.getByRole("table", {
      name: "The license compared with Kansas' record",
    });
    const rows = within(table)
      .getAllByRole("row")
      .map((row) => Array.from(row.children).map((cell) => cell.textContent));
    expect(rows).toEqual([
      ["Item", "The PA provided", "Kansas' record", "Match"],
      ["License number", "PA-000123", "PA-000123", "Yes"],
      ["License expiration date", "Jun 30, 2027", "Jun 30, 2028", "No"],
    ]);
    await expectNoAxeViolations(container);
  });
});
