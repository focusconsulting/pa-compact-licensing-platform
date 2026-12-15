import { describe, it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { useAuth } from "src/contexts/AuthContext";
import { expectNoAxeViolations } from "src/tests/axe";
import PaLoginPage from "./page";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock("src/contexts/AuthContext");

describe("the PA sign-in page", () => {
  it("signs in on the PA pool, says it is for PAs, and links to resetting a PA's password and to creating an account", async () => {
    const signIn = vi.fn().mockResolvedValue({ type: "success", session: {} });
    vi.mocked(useAuth).mockReturnValue({ signIn } as unknown as ReturnType<
      typeof useAuth
    >);

    const { container } = render(<PaLoginPage />);
    await userEvent.type(
      screen.getByRole("textbox", { name: /Email address/ }),
      "pat@example.com",
    );
    await userEvent.type(document.getElementById("password")!, "Passw0rd!");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));

    expect(signIn).toHaveBeenCalledWith("pa", "pat@example.com", "Passw0rd!");
    expect(screen.getByText("PAs")).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Forgot password?" }),
    ).toHaveAttribute("href", "/forgot-password?entry=pa");
    expect(
      screen.getByRole("link", { name: "Create an account" }),
    ).toHaveAttribute("href", "/pa/create-account");
    await expectNoAxeViolations(container);
  });
});
