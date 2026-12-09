import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { expectNoAxeViolations } from "src/tests/axe";
import type { Column } from "./DataTable";
import QueueList, { daysSince } from "./QueueList";

interface ApplicationRow {
  id: string;
  name: string;
  received: string;
}

const COLUMNS: Column<ApplicationRow>[] = [
  { key: "name", header: "Name", cell: (row) => row.name },
  { key: "received", header: "Received", cell: (row) => row.received },
];

const RILEY_RECEIVED_OCT_15: ApplicationRow = {
  id: "1",
  name: "Riley Sample",
  received: "2026-10-15",
};
const JORDAN_RECEIVED_OCT_29: ApplicationRow = {
  id: "2",
  name: "Jordan Sample",
  received: "2026-10-29",
};

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  // Today is Oct 30, 2026, which the ages below are counted from.
  vi.setSystemTime(new Date(2026, 9, 30, 9, 0));
});
afterEach(() => vi.useRealTimers());

describe("daysSince", () => {
  it.each([
    ["2026-10-30", 0],
    ["2026-10-29", 1],
    ["2026-10-15", 15],
  ])("counts %s as %i whole days before Oct 30, 2026", (date, days) => {
    expect(daysSince(date)).toBe(days);
  });
});

describe("QueueList", () => {
  it("heads the group with its name and count, then lists its records", async () => {
    const { container } = render(
      <QueueList
        heading="Needs work"
        intro="Check each one."
        columns={COLUMNS}
        rows={[RILEY_RECEIVED_OCT_15, JORDAN_RECEIVED_OCT_29]}
        rowKey={(row) => row.id}
        empty="Nothing needs work."
      />,
    );

    expect(
      screen.getByRole("heading", { level: 2, name: "Needs work (2)" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Check each one.")).toBeInTheDocument();
    expect(
      screen.getByRole("table", { name: "Needs work (2)" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: "Age" })).toBeNull();
    expect(screen.queryByText("Nothing needs work.")).toBeNull();
    await expectNoAxeViolations(container);
  });

  it("adds an Age column, in days since each record was received, when given receivedOn", () => {
    render(
      <QueueList
        heading="Needs work"
        columns={COLUMNS}
        rows={[RILEY_RECEIVED_OCT_15, JORDAN_RECEIVED_OCT_29]}
        rowKey={(row) => row.id}
        receivedOn={(row) => row.received}
        empty="Nothing needs work."
      />,
    );

    expect(
      screen.getByRole("columnheader", { name: "Age" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("cell", { name: "15 days" })).toBeInTheDocument();
    expect(screen.getByRole("cell", { name: "1 day" })).toBeInTheDocument();
  });

  it("shows the empty message and no table when there are no rows", () => {
    render(
      <QueueList
        heading="Ready to approve"
        columns={COLUMNS}
        rows={[]}
        rowKey={(row) => row.id}
        empty="No applications are ready to approve."
      />,
    );

    expect(
      screen.getByRole("heading", { name: "Ready to approve (0)" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("table")).toBeNull();
    expect(
      screen.getByText("No applications are ready to approve."),
    ).toBeInTheDocument();
  });

  it("shows the filters it is given, and calls onClearFilters when Clear filters is clicked", async () => {
    vi.useRealTimers();
    const onClearFilters = vi.fn();
    const { container } = render(
      <QueueList
        heading="Applications to review"
        columns={COLUMNS}
        rows={[RILEY_RECEIVED_OCT_15]}
        rowKey={(row) => row.id}
        empty="None."
        filters={["Needs work", "Oct 2026"]}
        onClearFilters={onClearFilters}
      />,
    );

    const filtersLine = screen.getByText("Viewing:");
    expect(
      within(filtersLine).getByText("Needs work, Oct 2026"),
    ).toBeInTheDocument();
    await userEvent.click(
      screen.getByRole("button", { name: "Clear filters" }),
    );
    expect(onClearFilters).toHaveBeenCalled();
    await expectNoAxeViolations(container);
  });

  it("shows no filters line when the list of filters is empty", () => {
    render(
      <QueueList
        heading="Needs work"
        columns={COLUMNS}
        rows={[RILEY_RECEIVED_OCT_15]}
        rowKey={(row) => row.id}
        empty="None."
        filters={[]}
      />,
    );

    expect(screen.queryByText("Viewing:")).toBeNull();
  });
});
