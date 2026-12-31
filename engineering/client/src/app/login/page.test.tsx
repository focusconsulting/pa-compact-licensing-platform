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

describe("the staff sign-in page", () => {
  it('shows the sign-in form with no "PAs" label, signs in as staff, and links to resetting a staff password', async () => {
    const signIn = vi.fn().mockResolvedValue({ type: "success", session: {} });
    vi.mocked(useAuth).mockReturnValue({ signIn } as unknown as ReturnType<
      typeof useAuth
    >);

    const { container } = render(<LoginPage />);

    expect(
      screen.getByRole("heading", { name: "Sign in" }),
    ).toBeInTheDocument();
    expect(screen.queryByText("PAs")).not.toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Forgot password?" }),
    ).toHaveAttribute("href", "/forgot-password?entry=staff");
    await typeEmailAndPasswordAndPressSignIn("jo@ks.example.gov", "password");
    expect(signIn.mock.calls).toEqual([
      ["staff", "jo@ks.example.gov", "password"],
    ]);
    await expectNoAxeViolations(container);
  });
});
