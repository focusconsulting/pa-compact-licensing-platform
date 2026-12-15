import { describe, it, expect, afterEach } from "vitest";
import { render, screen } from "@testing-library/react";

import { expectNoAxeViolations } from "src/tests/axe";
import CantGetACodePage from "./page";

afterEach(() => localStorage.clear());

describe("the page for someone who can't get a sign-in code", () => {
  it("says where the code comes from, whom to contact, and what happens next, with the contact kept as a placeholder", async () => {
    const { container } = render(<CantGetACodePage />);

    expect(
      screen.getByRole("heading", {
        level: 1,
        name: "If you can't get a sign-in code",
      }),
    ).toBeInTheDocument();
    expect(screen.getByText(/^Contact \{contact\}\./)).toBeInTheDocument();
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
