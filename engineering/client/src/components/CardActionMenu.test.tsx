import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { expectNoAxeViolations } from "src/tests/axe";
import CardActionMenu from "./CardActionMenu";

function renderActionsMenuForKansasPrivilege() {
  const deactivate = vi.fn();
  const report = vi.fn();
  const view = render(
    <CardActionMenu
      record="Kansas privilege"
      actions={[
        { key: "deactivate", label: "Deactivate", onSelect: deactivate },
        { key: "report", label: "Report discipline", onSelect: report },
      ]}
    />,
  );
  const toggle = screen.getByRole("button", {
    name: "Actions for Kansas privilege",
  });
  return { ...view, toggle, deactivate, report };
}

describe("the actions menu on a card", () => {
  it("is closed when first rendered", () => {
    const { toggle } = renderActionsMenuForKansasPrivilege();

    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("button", { name: "Deactivate" })).toBeNull();
  });

  it("shows its actions when the toggle is clicked", async () => {
    const { toggle, container } = renderActionsMenuForKansasPrivilege();

    await userEvent.click(toggle);

    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(
      screen.getAllByRole("button").map((button) => button.textContent),
    ).toEqual(["Actions", "Deactivate", "Report discipline"]);
    await expectNoAxeViolations(container);
  });

  it("calls only the clicked action's handler, then closes", async () => {
    const { toggle, report, deactivate } =
      renderActionsMenuForKansasPrivilege();

    await userEvent.click(toggle);
    await userEvent.click(
      screen.getByRole("button", { name: "Report discipline" }),
    );

    expect(report).toHaveBeenCalledOnce();
    expect(deactivate).not.toHaveBeenCalled();
    expect(toggle).toHaveAttribute("aria-expanded", "false");
  });

  it("stays open when a key other than Escape is pressed, and closes on Escape", async () => {
    const { toggle } = renderActionsMenuForKansasPrivilege();

    await userEvent.click(toggle);
    await userEvent.keyboard("a");
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    await userEvent.keyboard("{Escape}");

    expect(toggle).toHaveAttribute("aria-expanded", "false");
  });
});
