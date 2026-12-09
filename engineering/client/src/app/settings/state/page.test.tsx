import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { CognitoUserSession } from "amazon-cognito-identity-js";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useAuth } from "src/contexts/AuthContext";
import { CurrentUserProvider } from "src/contexts/CurrentUserContext";
import { getCurrentSession } from "src/lib/auth";
import { errorResponse, successResponse } from "src/tests/application";
import { expectNoAxeViolations } from "src/tests/axe";
import { routeFetch } from "src/tests/fetch";
import { standing, stateSettings } from "src/tests/settings";
import Page from "./page";

vi.mock("src/lib/auth");
vi.mock("src/contexts/AuthContext");
let query = "code=TX";
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams(query),
}));

const TEXAS = stateSettings({
  status: standing({
    code: "TX",
    name: "Texas",
    is_member: false,
    member_effective_on: null,
    is_live: false,
    accepts_sql_applications: false,
  }),
  privilege_fee_cents: null,
  practice_requirements_url: null,
  administrator: null,
});

beforeEach(() => {
  vi.clearAllMocks();
  query = "code=TX";
  vi.mocked(useAuth).mockReturnValue({
    isLoading: false,
    idToken: "valid-token",
    email: "commission@example.org",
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

function me(state: string | null, permissions: string[]) {
  return successResponse({
    user_id: "8f14e45f-ceea-467f-a0e6-2b5c3d1a9e2b",
    email: "commission@example.org",
    given_name: "Avery",
    family_name: "Sample",
    role: state ? "state_admin" : "compact_admin",
    state_code: state,
    is_active: true,
    permissions,
  });
}

const COMMISSION = me(null, ["read_general", "compact_admin"]);

function renderPage() {
  return render(
    <CurrentUserProvider>
      <Page />
    </CurrentUserProvider>,
  );
}

describe("a state's settings, for the Commission", () => {
  it("makes a state a member from the date given", async () => {
    const spy = routeFetch({
      "GET /api/me": COMMISSION,
      "GET /api/commission/states/TX": successResponse(TEXAS),
      "PUT /api/commission/states/TX": successResponse(TEXAS),
    });
    const { container } = renderPage();

    const since = within(
      await screen.findByRole("group", { name: "Member since" }),
    );
    await userEvent.selectOptions(since.getByRole("combobox"), "03");
    const [day, year] = since.getAllByRole("textbox");
    await userEvent.type(day, "1");
    await userEvent.type(year, "2026");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));

    await waitFor(() =>
      expect(
        spy.mock.calls.some(([input]) => (input as Request).method === "PUT"),
      ).toBe(true),
    );
    const [sent] = spy.mock.calls
      .map(([input]) => input as Request)
      .filter((r) => r.method === "PUT");
    expect(await sent.json()).toMatchObject({
      member_effective_on: "2026-03-01",
      accepts_sql_applications: false,
      privilege_fee_cents: null,
    });
    await expectNoAxeViolations(container);
  });

  it("asks the API for nothing without a state to show", async () => {
    query = "";
    const spy = routeFetch({ "GET /api/me": COMMISSION });
    renderPage();

    expect(
      await screen.findByText(
        "The settings couldn't be loaded. Refresh the page to try again.",
      ),
    ).toBeVisible();
    expect(
      spy.mock.calls.map(([input]) => new URL((input as Request).url).pathname),
    ).toEqual(["/api/me"]);
  });

  it("tells a state's administrator that only the Commission can open it", async () => {
    const spy = routeFetch({
      "GET /api/me": me("KS", ["read_general", "admin"]),
    });
    renderPage();

    expect(
      await screen.findByText(
        "Only the Commission can change another state's settings.",
      ),
    ).toBeVisible();
    expect(spy).toHaveBeenCalledTimes(1);
  });

  it("says when the state couldn't be loaded", async () => {
    query = "code=ZZ";
    routeFetch({
      "GET /api/me": COMMISSION,
      "GET /api/commission/states/ZZ": errorResponse("NOT_FOUND", 404),
    });
    renderPage();

    expect(
      await screen.findByText(
        "The settings couldn't be loaded. Refresh the page to try again.",
      ),
    ).toBeVisible();
  });
});
