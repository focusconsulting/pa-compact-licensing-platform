import { describe, expect, it } from "vitest";
import { render, screen, within } from "@testing-library/react";

import { expectNoAxeViolations } from "src/tests/axe";
import DataTable, { type Column } from "./DataTable";

interface ApplicationRow {
  id: string;
  name: string;
  received: string;
}

const NAME_AND_RECEIVED_COLUMNS: Column<ApplicationRow>[] = [
  { key: "name", header: "Name", cell: (row) => row.name },
  { key: "received", header: "Received", cell: (row) => row.received },
];

const TWO_APPLICATION_ROWS: ApplicationRow[] = [
  { id: "1", name: "Riley Sample", received: "Oct 15, 2026" },
  { id: "2", name: "Jordan Sample", received: "Oct 14, 2026" },
];

describe("a table of rows", () => {
  it("shows a table with its caption, whose first column heads each row", async () => {
    const { container } = render(
      <DataTable
        columns={NAME_AND_RECEIVED_COLUMNS}
        rows={TWO_APPLICATION_ROWS}
        rowKey={(row) => row.id}
        caption="Needs work"
      />,
    );

    const table = screen.getByRole("table", { name: "Needs work" });
    expect(
      within(table)
        .getAllByRole("columnheader")
        .map((cell) => cell.textContent),
    ).toEqual(["Name", "Received"]);
    expect(
      within(table)
        .getAllByRole("rowheader")
        .map((cell) => cell.textContent),
    ).toEqual(["Riley Sample", "Jordan Sample"]);
    expect(
      within(table).getByRole("cell", { name: "Oct 14, 2026" }),
    ).toBeInTheDocument();
    await expectNoAxeViolations(container);
  });
});
