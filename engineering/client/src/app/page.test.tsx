import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import {
  CurrentUserContext,
  type CurrentUser,
} from "src/contexts/CurrentUserContext";
import type { Permission } from "src/lib/navigation";
import { expectNoAxeViolations } from "src/tests/axe";
import Home from "./page";

function renderHome(permissions?: Permission[]) {
  const user = permissions
    ? ({ given_name: "Jordan", permissions } as CurrentUser)
    : null;
  return render(
    <CurrentUserContext.Provider value={{ user, error: null }}>
      <Home />
    </CurrentUserContext.Provider>,
  );
}

const cardHeadingsAndLinks = () =>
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
    const { container } = renderHome();

    expect(
      screen.getByRole("heading", { level: 1, name: "PA Compact" }),
    ).toBeInTheDocument();
    expect(cardHeadingsAndLinks()).toEqual([
      ["PAs", "Sign in or create an account", "/pa/create-account"],
      ["State and Commission staff", "Sign in as staff", "/login"],
      ["Look up a Compact Privilege", "Look up a PA", "/verify"],
    ]);
    await expectNoAxeViolations(container);
  });

  it("links the PAs card to the dashboard for a signed-in PA", async () => {
    const { container } = renderHome(["manage_own_record"]);

    expect(cardHeadingsAndLinks()).toEqual([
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
    (_, permissions) => {
      renderHome(permissions);

      expect(cardHeadingsAndLinks().map(([, , href]) => href)).toEqual([
        "/pa/create-account",
        "/dashboard",
        "/verify",
      ]);
    },
  );

  it("offers a signed-in user with no permissions the same links as a signed-out visitor", () => {
    renderHome([]);

    expect(cardHeadingsAndLinks().map(([, action]) => action)).toEqual([
      "Sign in or create an account",
      "Sign in as staff",
      "Look up a PA",
    ]);
  });
});
