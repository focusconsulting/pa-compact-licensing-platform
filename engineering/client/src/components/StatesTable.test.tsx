import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeAll, describe, expect, it, vi } from "vitest";

import { expectNoAxeViolations } from "src/tests/axe";
import { getCellTextsByRow, giveEveryElementASize } from "src/tests/page";
import {
  KANSAS_STATUS,
  makeStateStatus,
  NEBRASKA_STATUS,
  OKLAHOMA_STATUS,
} from "src/tests/settings";
import StatesTable from "./StatesTable";

// The confirmation dialog needs something it can focus.
beforeAll(giveEveryElementASize);

/** Kansas is live; Nebraska is ready to go live; Oklahoma can't yet be a state of qualifying license. */
const MEMBER_STATES = [KANSAS_STATUS, NEBRASKA_STATUS, OKLAHOMA_STATUS];

describe("the member states", () => {
  it("shows since when each state is a member, whether it is live, and whether it can be a state of qualifying license, with a link to its settings", async () => {
    const { container } = render(
      <StatesTable states={MEMBER_STATES} onMakeLive={vi.fn()} />,
    );

    expect(getCellTextsByRow(screen.getByRole("table"))).toEqual([
      [
        "State",
        "Member since",
        "Live",
        "Can be a state of qualifying license",
        "Settings",
      ],
      ["Kansas", "Jan 1, 2026", "Live", "Yes", "Edit Kansas"],
      ["Nebraska", "Mar 1, 2026", "Make Nebraska live", "Yes", "Edit Nebraska"],
      [
        "Oklahoma",
        "Jan 1, 2026",
        "Not yet",
        "Not yet: background check not in place",
        "Edit Oklahoma",
      ],
    ]);
    expect(screen.getByRole("link", { name: "Edit Kansas" })).toHaveAttribute(
      "href",
      "/settings/state?code=KS",
    );
    await expectNoAxeViolations(container);
  });

  it("offers to make Nebraska live, and not Oklahoma, which can't yet be a state of qualifying license, or Kansas, which is live", () => {
    render(<StatesTable states={MEMBER_STATES} onMakeLive={vi.fn()} />);

    const liveButtons = screen
      .getAllByRole("button", { name: /^Make .* live$/ })
      .map((button) => button.textContent);
    expect(liveButtons).toEqual(["Make Nebraska live"]);
  });

  it("says no for a member that can't be a state of qualifying license and has no reason given", () => {
    const iowa = makeStateStatus({
      code: "IA",
      name: "Iowa",
      is_live: false,
      can_be_qualifying_license_state: false,
    });
    render(<StatesTable states={[iowa]} onMakeLive={vi.fn()} />);

    const [, iowaRow] = getCellTextsByRow(screen.getByRole("table"));
    expect(iowaRow).toEqual([
      "Iowa",
      "Jan 1, 2026",
      "Not yet",
      "No",
      "Edit Iowa",
    ]);
  });

  it("calls onMakeLive with Nebraska once the Commission confirms in the dialog", async () => {
    const onMakeLive = vi.fn();
    render(<StatesTable states={MEMBER_STATES} onMakeLive={onMakeLive} />);

    await userEvent.click(
      screen.getByRole("button", { name: "Make Nebraska live" }),
    );
    const confirmDialog = screen.getByRole("dialog", {
      name: "Make Nebraska live?",
    });
    expect(
      within(confirmDialog).getByText(
        "PAs will be able to pick Nebraska. You can't undo this.",
      ),
    ).toBeInTheDocument();
    await userEvent.click(
      within(confirmDialog).getByRole("button", { name: "Make Nebraska live" }),
    );

    expect(onMakeLive).toHaveBeenCalledWith(NEBRASKA_STATUS);
  });

  it("does not call onMakeLive when the Commission presses Go back in the dialog", async () => {
    const onMakeLive = vi.fn();
    render(<StatesTable states={MEMBER_STATES} onMakeLive={onMakeLive} />);

    await userEvent.click(
      screen.getByRole("button", { name: "Make Nebraska live" }),
    );
    await userEvent.click(screen.getByRole("button", { name: "Go back" }));

    expect(onMakeLive).not.toHaveBeenCalled();
  });
});
