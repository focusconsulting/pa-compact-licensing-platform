import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";

import type { CognitoUserSession } from "amazon-cognito-identity-js";

import { useAuth } from "src/contexts/AuthContext";
import { CurrentUserProvider } from "src/contexts/CurrentUserContext";
import { getCurrentSession } from "src/lib/auth";
import { expectNoAxeViolations } from "src/tests/axe";
import { answerFetch, routeFetch } from "src/tests/fetch";
import DashboardPage from "./page";

vi.mock("src/lib/auth");
vi.mock("src/contexts/AuthContext");
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}));

const mockSignOut = vi.fn();

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(useAuth).mockReturnValue({
    isLoading: false,
    idToken: "valid-token",
    email: "user@example.com",
    signOut: mockSignOut,
    signIn: vi.fn(),
    completeNewPassword: vi.fn(),
    verifyTotpSetup: vi.fn(),
    answerTotp: vi.fn(),
  });
  vi.mocked(getCurrentSession).mockResolvedValue({
    getIdToken: () => ({ getJwtToken: () => "valid-token" }),
  } as CognitoUserSession);
});

const STAFF_USER = {
  user_id: "8f14e45f-ceea-467f-a0e6-2b5c3d1a9e2b",
  email: "user@example.com",
  given_name: "Jane",
  family_name: "Doe",
  role: "admin",
  state_code: "CA",
  is_active: true,
  permissions: ["read_general"],
};

function DashboardPageWithCurrentUser() {
  return (
    <CurrentUserProvider>
      <DashboardPage />
    </CurrentUserProvider>
  );
}

function answerCurrentUserWith(overrides: Record<string, unknown>) {
  answerFetch({ data: { ...STAFF_USER, ...overrides } });
}

function failCurrentUserWith(status: number) {
  answerFetch({ code: "FORBIDDEN", details: [] }, status);
}

describe("Dashboard page", () => {
  it("loads the PA dashboard, and not the account table, for a PA", async () => {
    routeFetch({
      "GET /api/me": Response.json({
        data: {
          ...STAFF_USER,
          role: "licensee",
          permissions: ["manage_own_record"],
        },
      }),
      "GET /api/me/dashboard": Response.json({
        data: {
          qualifying_license: null,
          applications: [],
          privileges: [],
          primary_action: {
            kind: "apply_for_participation",
            available: true,
            reasons: [],
          },
        },
      }),
      "GET /api/public/states": Response.json({ data: [] }),
    });

    render(<DashboardPageWithCurrentUser />);

    // One request each for the user, the PA's dashboard, and the list of states.
    await waitFor(() =>
      expect(vi.mocked(globalThis.fetch)).toHaveBeenCalledTimes(3),
    );
    expect(screen.queryByText("user@example.com")).not.toBeInTheDocument();
  });

  it("shows a staff user their name, email, role, state, and status in a table", async () => {
    answerCurrentUserWith({});

    render(<DashboardPageWithCurrentUser />);

    await waitFor(() =>
      expect(screen.getByText("user@example.com")).toBeInTheDocument(),
    );
    expect(screen.getByText("Jane Doe")).toBeInTheDocument();
    // USWDS draws a borderless table's top line only over cells marked as row headers.
    expect(
      screen.getAllByRole("rowheader").map((cell) => cell.textContent),
    ).toEqual(["Name", "Email", "Role", "State", "Status"]);
    expect(screen.getByText("admin")).toBeInTheDocument();
    expect(screen.getByText("CA")).toBeInTheDocument();
    expect(screen.getByText("Active")).toBeInTheDocument();
  });

  it("shows the status code when /api/me answers 403", async () => {
    failCurrentUserWith(403);

    render(<DashboardPageWithCurrentUser />);

    await waitFor(() => expect(screen.getByText("403")).toBeInTheDocument());
  });

  it('shows "Not authenticated" when there is no session', async () => {
    vi.mocked(getCurrentSession).mockResolvedValue(null);

    render(<DashboardPageWithCurrentUser />);

    await waitFor(() =>
      expect(screen.getByText("Not authenticated")).toBeInTheDocument(),
    );
  });

  it("shows one dash, for the name, when the user has no name and no state", async () => {
    answerCurrentUserWith({
      given_name: null,
      family_name: null,
      state_code: null,
    });

    render(<DashboardPageWithCurrentUser />);

    await waitFor(() => expect(screen.getByText("—")).toBeInTheDocument());
  });

  it("shows a generic error when the request fails with a non-Error value", async () => {
    vi.mocked(getCurrentSession).mockRejectedValue("offline");

    render(<DashboardPageWithCurrentUser />);

    await waitFor(() =>
      expect(screen.getByText("Failed to load user")).toBeInTheDocument(),
    );
  });

  it("shows an inactive user's status", async () => {
    answerCurrentUserWith({ is_active: false });

    render(<DashboardPageWithCurrentUser />);

    await waitFor(() =>
      expect(screen.getByText("Inactive")).toBeInTheDocument(),
    );
  });

  it("has no axe violations once the user loads", async () => {
    answerCurrentUserWith({});

    const { container } = render(<DashboardPageWithCurrentUser />);
    await screen.findByText("user@example.com");

    await expectNoAxeViolations(container);
  });

  it("has no axe violations when the user fails to load", async () => {
    failCurrentUserWith(403);

    const { container } = render(<DashboardPageWithCurrentUser />);
    await screen.findByText("403");

    await expectNoAxeViolations(container);
  });
});
