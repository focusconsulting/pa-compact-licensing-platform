import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import {
  CurrentUserContext,
  type CurrentUser,
} from "src/contexts/CurrentUserContext";
import type { Permission } from "src/lib/navigation";
import { expectNoAxeViolations } from "src/tests/axe";
import Home from "./page";

/** Renders the home page for a signed-in user who holds `permissions`, or for a signed-out visitor when none are given. */
function renderHomePage(permissions?: Permission[]) {
  const user = permissions
    ? ({ given_name: "Jordan", permissions } as CurrentUser)
    : null;
  return render(
    <CurrentUserContext.Provider value={{ user, error: null }}>
      <Home />
    </CurrentUserContext.Provider>,
  );
}

/** The heading, link text, and link address of each card on the page, in order. */
const getCardHeadingsAndLinks = () =>
  screen.getAllByRole("listitem").map((card) => {
    const link = within(card).getByRole("link");
    return [
      within(card).getByRole("heading", { level: 2 }).textContent,
      link.textContent,
      link.getAttribute("href"),
    ];
  });

describe("the home page", () => {
  it("offers a signed-out visitor the PA sign-in, the staff sign-in, and the lookup", async () => {
    const { container } = renderHomePage();

    expect(
      screen.getByRole("heading", { level: 1, name: "PA Compact" }),
    ).toBeInTheDocument();
    expect(getCardHeadingsAndLinks()).toEqual([
      ["PAs", "Sign in or create an account", "/pa/create-account"],
      ["State and Commission staff", "Sign in as staff", "/login"],
      ["Look up a Compact Privilege", "Look up a PA", "/verify"],
    ]);
    await expectNoAxeViolations(container);
  });

  it("links the PAs card to the dashboard for a signed-in PA", async () => {
    const { container } = renderHomePage(["manage_own_record"]);

    expect(getCardHeadingsAndLinks()).toEqual([
      ["PAs", "Go to your dashboard", "/dashboard"],
      ["State and Commission staff", "Sign in as staff", "/login"],
      ["Look up a Compact Privilege", "Look up a PA", "/verify"],
    ]);
    await expectNoAxeViolations(container);
  });

  it.each<[string, Permission[]]>([
    ["state staff", ["read_general", "write"]],
    ["Commission staff", ["read_general", "compact_admin"]],
  ])(
    "links the staff card to the dashboard for signed-in %s",
    (_staffKind, permissions) => {
      renderHomePage(permissions);

      expect(getCardHeadingsAndLinks()).toEqual([
        ["PAs", "Sign in or create an account", "/pa/create-account"],
        ["State and Commission staff", "Go to your dashboard", "/dashboard"],
        ["Look up a Compact Privilege", "Look up a PA", "/verify"],
      ]);
    },
  );

  it("offers a signed-in user with no permissions the same links as a signed-out visitor", () => {
    renderHomePage([]);

    expect(getCardHeadingsAndLinks()).toEqual([
      ["PAs", "Sign in or create an account", "/pa/create-account"],
      ["State and Commission staff", "Sign in as staff", "/login"],
      ["Look up a Compact Privilege", "Look up a PA", "/verify"],
    ]);
  });
});
