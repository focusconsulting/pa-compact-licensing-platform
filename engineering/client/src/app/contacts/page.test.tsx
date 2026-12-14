import { act, render, screen } from "@testing-library/react";
import type { CognitoUserSession } from "amazon-cognito-identity-js";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useAuth } from "src/contexts/AuthContext";
import {
  type CurrentUser,
  CurrentUserContext,
  CurrentUserProvider,
} from "src/contexts/CurrentUserContext";
import { getCurrentSession } from "src/lib/auth";
import { errorResponse, successResponse } from "src/tests/application";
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
    verifyTotpSetup: vi.fn(),
    answerTotp: vi.fn(),
  });
  vi.mocked(getCurrentSession).mockResolvedValue({
    getIdToken: () => ({ getJwtToken: () => "valid-token" }),
  } as CognitoUserSession);
});

function staff(state: string | null): CurrentUser {
  return {
    user_id: "8f14e45f-ceea-467f-a0e6-2b5c3d1a9e2b",
    email: "staff@example.org",
    given_name: "Taylor",
    family_name: "Sample",
    role: state ? "state_staff" : "compact_admin",
    state_code: state,
    is_active: true,
    permissions: state ? ["read_general"] : ["read_general", "compact_admin"],
  };
}

function me(state: string | null) {
  return successResponse(staff(state));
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
      "GET /api/states/OK/member-contacts": successResponse(MEMBERS),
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
      "GET /api/commission/member-contacts": successResponse(MEMBERS),
    });
    renderPage();

    expect(await screen.findByText("Kai Kansas")).toBeInTheDocument();
    expect(screen.getByText("No contact added yet")).toBeInTheDocument();
  });

  it("tells staff in a state that is not a member that the page opens once it joins", async () => {
    routeFetch({
      "GET /api/me": me("NE"),
      "GET /api/states/NE/member-contacts": errorResponse("NOT_FOUND", 404),
    });
    renderPage();

    expect(
      await screen.findByText("Not available for your state yet"),
    ).toBeVisible();
    expect(screen.queryByText("Something went wrong")).not.toBeInTheDocument();
  });

  it("tells a PA the page is only for staff, without asking the API", async () => {
    routeFetch({
      "GET /api/me": successResponse({
        user_id: "8f14e45f-ceea-467f-a0e6-2b5c3d1a9e2b",
        email: "pa@example.org",
        given_name: "Pat",
        family_name: "Sample",
        role: "licensee",
        state_code: null,
        is_active: true,
        permissions: ["manage_own_record"],
      }),
    });
    renderPage();

    expect(
      await screen.findByText("Only for state and Commission staff"),
    ).toBeVisible();
    // Only the call for the signed-in user: the page never asks for the directory.
    expect(vi.mocked(globalThis.fetch)).toHaveBeenCalledTimes(1);
  });

  it("says when the contacts couldn't be loaded", async () => {
    routeFetch({
      "GET /api/me": me("OK"),
      "GET /api/states/OK/member-contacts": errorResponse(
        "INTERNAL_ERROR",
        500,
      ),
    });
    renderPage();

    expect(
      await screen.findByText(
        "The state contacts couldn't be loaded. Refresh the page to try again.",
      ),
    ).toBeVisible();
  });

  it("shows only the latest load when the signed-in user changes", async () => {
    let finishFirstLoad: (response: Response) => void = () => {};
    vi.mocked(globalThis.fetch).mockImplementation(async (input) => {
      const path = new URL((input as Request).url).pathname;
      if (path === "/api/states/NE/member-contacts") {
        return new Promise<Response>((resolve) => {
          finishFirstLoad = resolve;
        });
      }
      return Response.json({ data: MEMBERS });
    });
    const as = (user: CurrentUser) => (
      <CurrentUserContext.Provider value={{ user, error: null }}>
        <Page />
      </CurrentUserContext.Provider>
    );
    const { rerender } = render(as(staff("NE")));

    rerender(as(staff("OK")));
    expect(await screen.findByText("Kai Kansas")).toBeInTheDocument();
    await act(async () => {
      finishFirstLoad(
        Response.json({ code: "NOT_FOUND", details: [] }, { status: 404 }),
      );
    });

    expect(screen.getByText("Kai Kansas")).toBeInTheDocument();
    expect(
      screen.queryByText("Not available for your state yet"),
    ).not.toBeInTheDocument();
  });
});
