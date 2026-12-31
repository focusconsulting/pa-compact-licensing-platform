import { describe, it, expect, afterEach } from "vitest";
import { render, screen } from "@testing-library/react";

import { expectNoAxeViolations } from "src/tests/axe";
import CantGetACodePage from "./page";

afterEach(() => localStorage.clear());

describe("the page for someone who can't get a sign-in code", () => {
  it("says where the code comes from, whom staff and PAs each contact, and what happens next", async () => {
    const { container } = render(<CantGetACodePage />);

    expect(
      screen.getByRole("heading", {
        level: 1,
        name: "If you can't get a sign-in code",
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "If you are state or Commission staff, ask the administrator who created your account. If you are a PA, contact the PA Compact Commission. They'll check who you are before they reset your sign-in code.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { level: 2, name: "What happens next" }),
    ).toBeInTheDocument();
    await expectNoAxeViolations(container);
  });

  it("leads back to the sign-in page the browser last used", () => {
    localStorage.setItem("pa-compact.signInEntry", "pa");

    render(<CantGetACodePage />);

    expect(
      screen.getByRole("link", { name: "Back to sign in" }),
    ).toHaveAttribute("href", "/pa/login");
  });
});
