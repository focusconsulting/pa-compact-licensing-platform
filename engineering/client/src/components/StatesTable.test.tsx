import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeAll, describe, expect, it, vi } from "vitest";

import { expectNoAxeViolations } from "src/tests/axe";
import { compactSettings, standing } from "src/tests/settings";
import StatesTable from "./StatesTable";

// The modal's focus trap counts an element as visible only if it has layout, which jsdom never gives.
beforeAll(() => {
  vi.spyOn(Element.prototype, "getClientRects").mockReturnValue([
    {},
  ] as unknown as DOMRectList);
});

const MEMBERS = compactSettings().states.filter((state) => state.is_member);

describe("the member states", () => {
  it("shows each state's standing and links to its settings", async () => {
    const { container } = render(
      <StatesTable states={MEMBERS} onMakeLive={vi.fn()} />,
    );

    const [, kansas, nebraska, oklahoma] = screen.getAllByRole("row");
    expect(within(kansas).getByText("Jan 1, 2026")).toBeInTheDocument();
    expect(within(kansas).getByText("Live")).toBeInTheDocument();
    expect(within(kansas).getByText("Yes")).toBeInTheDocument();
    expect(
      within(kansas).getByRole("link", { name: "Edit Kansas" }),
    ).toHaveAttribute("href", "/settings/state?code=KS");
    expect(
      within(nebraska).getByRole("button", { name: "Make Nebraska live" }),
    ).toBeInTheDocument();
    expect(within(nebraska).getByText("Yes")).toBeInTheDocument();
    expect(within(oklahoma).getByText("Not yet")).toBeInTheDocument();
    expect(
      within(oklahoma).getByText("Not yet: background check not in place"),
    ).toBeInTheDocument();
    await expectNoAxeViolations(container);
  });

  it("offers to make a state live only once it can be a state of qualifying license", () => {
    render(<StatesTable states={MEMBERS} onMakeLive={vi.fn()} />);

    const liveButtons = screen
      .getAllByRole("button", { name: /^Make .* live$/ })
      .map((button) => button.textContent);
    expect(liveButtons).toEqual(["Make Nebraska live"]);
  });

  it("says no for a member that can't be a state of qualifying license and has no reason given", () => {
    const iowa = standing({
      code: "IA",
      name: "Iowa",
      is_live: false,
      can_be_sql: false,
    });
    render(<StatesTable states={[iowa]} onMakeLive={vi.fn()} />);

    const [, row] = screen.getAllByRole("row");
    expect(Array.from(row.children, (column) => column.textContent)).toEqual([
      "Iowa",
      "Jan 1, 2026",
      "Not yet",
      "No",
      "Edit Iowa",
    ]);
  });

  it("makes a state live only once the Commission confirms", async () => {
    const onMakeLive = vi.fn();
    render(<StatesTable states={MEMBERS} onMakeLive={onMakeLive} />);

    await userEvent.click(
      screen.getByRole("button", { name: "Make Nebraska live" }),
    );
    const confirm = screen.getByRole("dialog", {
      name: "Make Nebraska live?",
    });
    expect(
      within(confirm).getByText(
        "PAs will be able to pick Nebraska. You can't undo this.",
      ),
    ).toBeInTheDocument();
    await userEvent.click(
      within(confirm).getByRole("button", { name: "Make Nebraska live" }),
    );

    expect(onMakeLive).toHaveBeenCalledWith(MEMBERS[1]);
  });

  it("does nothing when the Commission goes back", async () => {
    const onMakeLive = vi.fn();
    render(<StatesTable states={MEMBERS} onMakeLive={onMakeLive} />);

    await userEvent.click(
      screen.getByRole("button", { name: "Make Nebraska live" }),
    );
    await userEvent.click(screen.getByRole("button", { name: "Go back" }));

    expect(onMakeLive).not.toHaveBeenCalled();
  });
});
