import { describe, it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";

import { useAuth } from "src/contexts/AuthContext";
import { expectNoAxeViolations } from "src/tests/axe";
import { typeEmailAndPasswordAndPressSignIn } from "src/tests/signIn";
import PaLoginPage from "./page";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock("src/contexts/AuthContext");

/** Renders the page with `signIn` as the sign-in call the form makes. */
function renderPaSignInPage(signIn = vi.fn()) {
  vi.mocked(useAuth).mockReturnValue({ signIn } as unknown as ReturnType<
    typeof useAuth
  >);
  return render(<PaLoginPage />);
}

describe("the PA sign-in page", () => {
  it("signs in as a PA, not as staff, with the email and password typed", async () => {
    const signIn = vi.fn().mockResolvedValue({ type: "success", session: {} });
    renderPaSignInPage(signIn);

    await typeEmailAndPasswordAndPressSignIn("pat@example.com", "Passw0rd!");

    expect(signIn.mock.calls).toEqual([["pa", "pat@example.com", "Passw0rd!"]]);
  });

  it("says it is for PAs", () => {
    renderPaSignInPage();

    expect(screen.getByText("PAs")).toBeInTheDocument();
  });

  it("links to resetting a PA's password", () => {
    renderPaSignInPage();

    expect(
      screen.getByRole("link", { name: "Forgot password?" }),
    ).toHaveAttribute("href", "/forgot-password?entry=pa");
  });

  it("links to creating an account", () => {
    renderPaSignInPage();

    expect(
      screen.getByRole("link", { name: "Create an account" }),
    ).toHaveAttribute("href", "/pa/create-account");
  });

  it("has no accessibility errors", async () => {
    const { container } = renderPaSignInPage();

    await expectNoAxeViolations(container);
  });
});
