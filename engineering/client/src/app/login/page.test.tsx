import { describe, it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";

import { useAuth } from "src/contexts/AuthContext";
import { expectNoAxeViolations } from "src/tests/axe";
import { typeEmailAndPasswordAndPressSignIn } from "src/tests/signIn";
import LoginPage from "./page";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock("src/contexts/AuthContext");

/** Renders the page with `signIn` as the sign-in call the form makes. */
function renderStaffSignInPage(signIn = vi.fn()) {
  vi.mocked(useAuth).mockReturnValue({ signIn } as unknown as ReturnType<
    typeof useAuth
  >);
  return render(<LoginPage />);
}

describe("the staff sign-in page", () => {
  it("signs in as staff, not as a PA, with the email and password typed", async () => {
    const signIn = vi.fn().mockResolvedValue({ type: "success", session: {} });
    renderStaffSignInPage(signIn);

    await typeEmailAndPasswordAndPressSignIn("jo@ks.example", "Passw0rd!");

    expect(signIn.mock.calls).toEqual([
      ["staff", "jo@ks.example", "Passw0rd!"],
    ]);
  });

  it("does not say it is for PAs, as the PA sign-in page does", () => {
    renderStaffSignInPage();

    expect(
      screen.getByRole("heading", { name: "Sign in" }),
    ).toBeInTheDocument();
    expect(screen.queryByText("PAs")).not.toBeInTheDocument();
  });

  it("links to resetting a staff password", () => {
    renderStaffSignInPage();

    expect(
      screen.getByRole("link", { name: "Forgot password?" }),
    ).toHaveAttribute("href", "/forgot-password?entry=staff");
  });

  it("has no accessibility errors", async () => {
    const { container } = renderStaffSignInPage();

    await expectNoAxeViolations(container);
  });
});
