import { render, screen } from "@testing-library/react";
import type { CognitoUserSession } from "amazon-cognito-identity-js";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useAuth } from "src/contexts/AuthContext";
import { CurrentUserProvider } from "src/contexts/CurrentUserContext";
import { getCurrentSession } from "src/lib/auth";
import { failure, ok } from "src/tests/application";
import { expectNoAxeViolations } from "src/tests/axe";
import { routeFetch } from "src/tests/fetch";
import { MEMBERS } from "src/tests/settings";
import Page from "./page";

vi.mock("src/lib/auth");
vi.mock("src/contexts/AuthContext");
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}));

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(useAuth).mockReturnValue({
    isLoading: false,
    idToken: "valid-token",
    email: "staff@example.org",
    signOut: vi.fn(),
    signIn: vi.fn(),
    completeNewPassword: vi.fn(),
  });
  vi.mocked(getCurrentSession).mockResolvedValue({
    getIdToken: () => ({ getJwtToken: () => "valid-token" }),
  } as CognitoUserSession);
});

function me(state: string | null) {
  return ok({
    user_id: "8f14e45f-ceea-467f-a0e6-2b5c3d1a9e2b",
    email: "staff@example.org",
    given_name: "Taylor",
    family_name: "Sample",
    role: state ? "state_staff" : "compact_admin",
    state_code: state,
    is_active: true,
    permissions: state ? ["read_general"] : ["read_general", "compact_admin"],
  });
}

function renderPage() {
  return render(
    <CurrentUserProvider>
      <Page />
    </CurrentUserProvider>,
  );
}

describe("the state contacts page", () => {
  it("shows a state's staff every member state's contact", async () => {
    routeFetch({
      "GET /api/me": me("OK"),
      "GET /api/states/OK/member-contacts": ok(MEMBERS),
    });
    const { container } = renderPage();

    expect(
      await screen.findByRole("heading", { level: 1, name: "State contacts" }),
    ).toBeInTheDocument();
    expect(await screen.findByText("Kai Kansas")).toBeInTheDocument();
    await expectNoAxeViolations(container);
  });

  it("shows the Commission every member state's contact", async () => {
    routeFetch({
      "GET /api/me": me(null),
      "GET /api/commission/member-contacts": ok(MEMBERS),
    });
    renderPage();

    expect(await screen.findByText("No contact added yet")).toBeInTheDocument();
  });

  it("says when the contacts couldn't be loaded", async () => {
    routeFetch({
      "GET /api/me": me("NE"),
      "GET /api/states/NE/member-contacts": failure("NOT_FOUND", 404),
    });
    renderPage();

    expect(
      await screen.findByText(
        "The settings couldn't be loaded. Refresh the page to try again.",
      ),
    ).toBeVisible();
  });
});
