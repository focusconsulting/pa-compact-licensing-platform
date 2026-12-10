import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { CognitoUserSession } from "amazon-cognito-identity-js";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useAuth } from "src/contexts/AuthContext";
import { CurrentUserProvider } from "src/contexts/CurrentUserContext";
import { getCurrentSession } from "src/lib/auth";
import { errorResponse, successResponse } from "src/tests/application";
import { expectNoAxeViolations } from "src/tests/axe";
import { routeFetch } from "src/tests/fetch";
import { stateSettings } from "src/tests/settings";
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
    verifyTotpSetup: vi.fn(),
    answerTotp: vi.fn(),
  });
  vi.mocked(getCurrentSession).mockResolvedValue({
    getIdToken: () => ({ getJwtToken: () => "valid-token" }),
  } as CognitoUserSession);
});

function me(role: string, state: string | null, permissions: string[]) {
  return successResponse({
    user_id: "8f14e45f-ceea-467f-a0e6-2b5c3d1a9e2b",
    email: "staff@example.org",
    given_name: "Avery",
    family_name: "Sample",
    role,
    state_code: state,
    is_active: true,
    permissions,
  });
}

const KANSAS_ADMIN = me("state_admin", "KS", ["read_general", "admin"]);

function renderPage() {
  return render(
    <CurrentUserProvider>
      <Page />
    </CurrentUserProvider>,
  );
}

describe("a state administrator's settings", () => {
  it("shows and saves the administrator's own state", async () => {
    const spy = routeFetch({
      "GET /api/me": KANSAS_ADMIN,
      "GET /api/states/KS/settings": successResponse(stateSettings()),
      "PUT /api/states/KS/settings": successResponse(stateSettings()),
    });
    const { container } = renderPage();

    await userEvent.click(
      await screen.findByRole("button", { name: "Save changes" }),
    );

    expect(await screen.findByText("Your changes are saved.")).toBeVisible();
    const [sent] = spy.mock.calls
      .map(([input]) => input as Request)
      .filter((r) => r.method === "PUT");
    // Only the state's own settings: nothing about its standing, which only the Commission sets.
    expect(Object.keys(await sent.json()).sort()).toEqual([
      "administrator",
      "applications_emails",
      "discipline_emails",
      "jurisprudence_requirement",
      "other_compliance_requirement",
      "practice_requirements_url",
      "prescriptive_authority_requirement",
      "privilege_fee_cents",
      "privileges_emails",
      "supervision_agreement_requirement",
    ]);
    await expectNoAxeViolations(container);
  });

  it("says when the state's settings couldn't be loaded", async () => {
    routeFetch({
      "GET /api/me": KANSAS_ADMIN,
      "GET /api/states/KS/settings": errorResponse("FORBIDDEN", 403),
    });
    renderPage();

    expect(
      await screen.findByText(
        "The settings couldn't be loaded. Refresh the page to try again.",
      ),
    ).toBeVisible();
  });

  it("tells state staff without the admin permission that they can't change settings", async () => {
    routeFetch({ "GET /api/me": me("state_staff", "KS", ["read_general"]) });
    renderPage();

    expect(
      await screen.findByText(
        "Only a state's administrator or the Commission can change settings.",
      ),
    ).toBeVisible();
  });

  it("shows nothing when it can't tell who is signed in", async () => {
    routeFetch({ "GET /api/me": errorResponse("INTERNAL_ERROR", 500) });
    const { container } = renderPage();

    await waitFor(() => expect(container).toBeEmptyDOMElement());
  });
});
