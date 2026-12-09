import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { useAuth } from "src/contexts/AuthContext";
import { expectNoAxeViolations } from "src/tests/axe";
import LoginPage from "./page";

const mockPush = vi.hoisted(() => vi.fn());

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: mockPush }) }));
vi.mock("src/contexts/AuthContext");

const mockSignIn = vi.fn();
const mockCompleteNewPassword = vi.fn();

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(useAuth).mockReturnValue({
    signIn: mockSignIn,
    completeNewPassword: mockCompleteNewPassword,
    signOut: vi.fn(),
    isLoading: false,
    idToken: null,
    email: null,
  } as ReturnType<typeof useAuth>);
});

describe("LoginPage", () => {
  it("renders the sign-in form", () => {
    render(<LoginPage />);
    expect(
      screen.getByRole("heading", { name: /Sign in/i }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /Sign in/i }),
    ).toBeInTheDocument();
  });

  it("goes to the dashboard after a successful sign-in", async () => {
    const user = userEvent.setup();
    mockSignIn.mockResolvedValue({ type: "success", session: {} });

    render(<LoginPage />);
    await user.type(
      screen.getByRole("textbox", { name: /Email address/i }),
      "test@example.com",
    );
    await user.type(document.getElementById("password")!, "password123");
    await user.click(screen.getByRole("button", { name: /Sign in/i }));

    await waitFor(() => expect(mockPush).toHaveBeenCalledWith("/dashboard"));
  });

  it("shows the set-password form when sign-in answers newPasswordRequired", async () => {
    const user = userEvent.setup();
    mockSignIn.mockResolvedValue({
      type: "newPasswordRequired",
      user: {},
      userAttributes: { phone_number: "+1234" },
    });

    render(<LoginPage />);
    await user.type(
      screen.getByRole("textbox", { name: /Email address/i }),
      "test@example.com",
    );
    await user.type(document.getElementById("password")!, "password");
    await user.click(screen.getByRole("button", { name: /Sign in/i }));

    await waitFor(() =>
      expect(
        screen.getByRole("heading", { name: /Set a new password/i }),
      ).toBeInTheDocument(),
    );
  });

  it("shows the error's message when sign-in fails", async () => {
    const user = userEvent.setup();
    mockSignIn.mockRejectedValue(new Error("Incorrect username or password"));

    render(<LoginPage />);
    await user.type(
      screen.getByRole("textbox", { name: /Email address/i }),
      "bad@example.com",
    );
    await user.type(document.getElementById("password")!, "wrongpass");
    await user.click(screen.getByRole("button", { name: /Sign in/i }));

    await waitFor(() =>
      expect(
        screen.getByText(/Incorrect username or password/i),
      ).toBeInTheDocument(),
    );
  });

  it("says the passwords do not match when the two new passwords differ", async () => {
    const user = userEvent.setup();
    mockSignIn.mockResolvedValue({
      type: "newPasswordRequired",
      user: {},
      userAttributes: {},
    });

    render(<LoginPage />);
    await user.type(
      screen.getByRole("textbox", { name: /Email address/i }),
      "test@example.com",
    );
    await user.type(document.getElementById("password")!, "pass");
    await user.click(screen.getByRole("button", { name: /Sign in/i }));

    await waitFor(() => screen.getByLabelText(/New password/));
    await user.type(screen.getByLabelText(/New password/), "NewPass123!");
    await user.type(
      screen.getByLabelText(/Confirm new password/),
      "DifferentPass!",
    );
    await user.click(screen.getByRole("button", { name: /Set password/i }));

    expect(screen.getByText(/Passwords do not match/i)).toBeInTheDocument();
  });

  it("goes to the dashboard after a successful password change", async () => {
    const user = userEvent.setup();
    mockSignIn.mockResolvedValue({
      type: "newPasswordRequired",
      user: {},
      userAttributes: {},
    });
    mockCompleteNewPassword.mockResolvedValue(undefined);

    render(<LoginPage />);
    await user.type(
      screen.getByRole("textbox", { name: /Email address/i }),
      "test@example.com",
    );
    await user.type(document.getElementById("password")!, "pass");
    await user.click(screen.getByRole("button", { name: /Sign in/i }));

    await waitFor(() => screen.getByLabelText(/New password/));
    await user.type(screen.getByLabelText(/New password/), "NewPass123!");
    await user.type(
      screen.getByLabelText(/Confirm new password/),
      "NewPass123!",
    );
    await user.click(screen.getByRole("button", { name: /Set password/i }));

    await waitFor(() => expect(mockPush).toHaveBeenCalledWith("/dashboard"));
  });

  it("shows the error's message when the password change fails", async () => {
    const user = userEvent.setup();
    mockSignIn.mockResolvedValue({
      type: "newPasswordRequired",
      user: {},
      userAttributes: {},
    });
    mockCompleteNewPassword.mockRejectedValue(
      new Error("Password policy not met"),
    );

    render(<LoginPage />);
    await user.type(
      screen.getByRole("textbox", { name: /Email address/i }),
      "test@example.com",
    );
    await user.type(document.getElementById("password")!, "pass");
    await user.click(screen.getByRole("button", { name: /Sign in/i }));

    await waitFor(() => screen.getByLabelText(/New password/));
    await user.type(screen.getByLabelText(/New password/), "NewPass123!");
    await user.type(
      screen.getByLabelText(/Confirm new password/),
      "NewPass123!",
    );
    await user.click(screen.getByRole("button", { name: /Set password/i }));

    await waitFor(() =>
      expect(screen.getByText(/Password policy not met/i)).toBeInTheDocument(),
    );
  });

  it("shows a generic error when sign-in fails with a non-Error value", async () => {
    const user = userEvent.setup();
    mockSignIn.mockRejectedValue("network down");

    render(<LoginPage />);
    await user.type(
      screen.getByRole("textbox", { name: /Email address/i }),
      "a@example.com",
    );
    await user.type(document.getElementById("password")!, "pass");
    await user.click(screen.getByRole("button", { name: /Sign in/i }));

    await waitFor(() =>
      expect(screen.getByText("Sign in failed")).toBeInTheDocument(),
    );
  });

  it("shows a generic error when the password change fails with a non-Error value", async () => {
    const user = userEvent.setup();
    mockSignIn.mockResolvedValue({
      type: "newPasswordRequired",
      user: {},
      userAttributes: {},
    });
    mockCompleteNewPassword.mockRejectedValue("network down");

    render(<LoginPage />);
    await user.type(
      screen.getByRole("textbox", { name: /Email address/i }),
      "a@example.com",
    );
    await user.type(document.getElementById("password")!, "pass");
    await user.click(screen.getByRole("button", { name: /Sign in/i }));
    await waitFor(() => screen.getByLabelText(/New password/));
    await user.type(screen.getByLabelText(/New password/), "NewPass123!");
    await user.type(
      screen.getByLabelText(/Confirm new password/),
      "NewPass123!",
    );
    await user.click(screen.getByRole("button", { name: /Set password/i }));

    await waitFor(() =>
      expect(screen.getByText("Password change failed")).toBeInTheDocument(),
    );
  });

  it("has no axe violations on the sign-in form", async () => {
    const { container } = render(<LoginPage />);
    await expectNoAxeViolations(container);
  });

  it("has no axe violations on the set-password form", async () => {
    const user = userEvent.setup();
    mockSignIn.mockResolvedValue({
      type: "newPasswordRequired",
      user: {},
      userAttributes: {},
    });

    const { container } = render(<LoginPage />);
    await user.type(
      screen.getByRole("textbox", { name: /Email address/i }),
      "test@example.com",
    );
    await user.type(document.getElementById("password")!, "password");
    await user.click(screen.getByRole("button", { name: /Sign in/i }));
    await screen.findByRole("heading", { name: /Set a new password/i });

    await expectNoAxeViolations(container);
  });
});

describe("LoginPage, in a build that sets the local password", () => {
  /**
   * Imports the page afresh with the password set, because the page decides whether to
   * list the seeded users when its module loads.
   */
  async function renderPageWithLocalPassword() {
    vi.stubEnv("NEXT_PUBLIC_DEV_SIGN_IN_PASSWORD", "Local-Passw0rd!");
    vi.resetModules();
    vi.doMock("src/lib/devSignIns", () => ({
      listMockUsers: () => Promise.resolve(["avery.active@demo.example"]),
    }));
    const auth = await import("src/contexts/AuthContext");
    vi.mocked(auth.useAuth).mockReturnValue({
      signIn: mockSignIn,
      completeNewPassword: mockCompleteNewPassword,
      signOut: vi.fn(),
      isLoading: false,
      idToken: null,
      email: null,
    } as ReturnType<typeof useAuth>);
    const { default: LoginPageWithLocalPassword } = await import("./page");
    const view = render(<LoginPageWithLocalPassword />);
    vi.unstubAllEnvs();
    return view;
  }

  it("signs in with the local password when a seeded user is clicked, and fills the form with what it sent", async () => {
    mockSignIn.mockResolvedValue({ type: "success", session: {} });
    await renderPageWithLocalPassword();

    await userEvent.click(
      await screen.findByRole("button", { name: "avery.active@demo.example" }),
    );

    expect(mockSignIn).toHaveBeenCalledWith(
      "avery.active@demo.example",
      "Local-Passw0rd!",
    );
    expect(screen.getByRole("textbox", { name: /Email address/i })).toHaveValue(
      "avery.active@demo.example",
    );
    expect(document.getElementById("password")).toHaveValue("Local-Passw0rd!");
    await waitFor(() => expect(mockPush).toHaveBeenCalledWith("/dashboard"));
  });
});

describe("LoginPage, in a build that does not set the local password", () => {
  it("has no list of seeded users", () => {
    render(<LoginPage />);

    expect(screen.queryByText("Seeded users")).toBeNull();
  });
});
