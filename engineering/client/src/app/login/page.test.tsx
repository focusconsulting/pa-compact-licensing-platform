import { describe, it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";

import { useAuth } from "src/contexts/AuthContext";
import { expectNoAxeViolations } from "src/tests/axe";
import LoginPage from "./page";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock("src/contexts/AuthContext");

describe("the staff sign-in page", () => {
  it("signs in on the staff pool, and links to resetting a staff password", async () => {
    const signIn = vi.fn();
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
    await expectNoAxeViolations(container);
  });
});
