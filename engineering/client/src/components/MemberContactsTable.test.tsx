import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { expectNoAxeViolations } from "src/tests/axe";
import { getCellTextsByRow } from "src/tests/page";
import { MEMBER_CONTACTS } from "src/tests/settings";
import MemberContactsTable from "./MemberContactsTable";

describe("the state contacts directory", () => {
  it("shows each member state's contact with a link to email them, or that the state has none yet", async () => {
    const { container } = render(
      <MemberContactsTable members={MEMBER_CONTACTS} />,
    );

    expect(getCellTextsByRow(screen.getByRole("table"))).toEqual([
      ["State", "Contact", "Email", "Phone"],
      ["Kansas", "Kai Kansas", "kai@ks.example", "555-0100"],
      ["Oklahoma", "No contact added yet", "", ""],
    ]);
    expect(
      screen.getByRole("link", { name: "kai@ks.example" }),
    ).toHaveAttribute("href", "mailto:kai@ks.example");
    await expectNoAxeViolations(container);
  });
});
