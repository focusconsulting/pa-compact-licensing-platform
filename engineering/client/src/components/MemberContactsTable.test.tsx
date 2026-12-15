import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { expectNoAxeViolations } from "src/tests/axe";
import { MEMBERS } from "src/tests/settings";
import MemberContactsTable from "./MemberContactsTable";

describe("the state contacts directory", () => {
  it("shows each member state's contact, or that it has none yet", async () => {
    const { container } = render(<MemberContactsTable members={MEMBERS} />);

    const [, kansas, oklahoma] = screen.getAllByRole("row");
    expect(within(kansas).getByText("Kai Kansas")).toBeInTheDocument();
    expect(
      within(kansas).getByRole("link", { name: "kai@ks.example" }),
    ).toHaveAttribute("href", "mailto:kai@ks.example");
    expect(within(kansas).getByText("555-0100")).toBeInTheDocument();
    expect(
      within(oklahoma).getByText("No contact added yet"),
    ).toBeInTheDocument();
    await expectNoAxeViolations(container);
  });
});
