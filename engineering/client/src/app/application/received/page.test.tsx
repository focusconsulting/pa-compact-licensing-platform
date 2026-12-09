import { render, screen, waitFor } from "@testing-library/react";
import type { CognitoUserSession } from "amazon-cognito-identity-js";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useAuth } from "src/contexts/AuthContext";
import { getCurrentSession } from "src/lib/auth";
import {
  STATES,
  errorResponse,
  makeApplication,
  successResponse,
} from "src/tests/application";
import { expectNoAxeViolations } from "src/tests/axe";
import { routeFetch } from "src/tests/fetch";
import Page from "./page";

vi.mock("src/lib/auth");
vi.mock("src/contexts/AuthContext");
const replace = vi.fn();
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace }),
}));

const SUBMITTED_APPLICATION = makeApplication({
  status: "submitted",
  opened_at: "2026-10-14T15:00:00Z",
});

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(useAuth).mockReturnValue({
    isLoading: false,
    idToken: "valid-token",
    email: "pa@example.com",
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

/** Answers the page's requests with a submitted application, unless `overrides` says otherwise. */
function routeReceivedPageRequests(overrides: Record<string, Response> = {}) {
  return routeFetch({
    "GET /api/me/applications": successResponse([SUBMITTED_APPLICATION]),
    "GET /api/public/states": successResponse(STATES),
    ...overrides,
  });
}

describe("the application received page", () => {
  it("says when the PA applied and what the state does next", async () => {
    routeReceivedPageRequests();
    const { container } = render(<Page />);

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "Application received",
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "You applied on Oct 14, 2026. Kansas will review it next.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getAllByRole("listitem").map((item) => item.textContent),
    ).toEqual([
      "Kansas checks your license against its records.",
      "To join the PA Compact, submit to a criminal background check, including fingerprints, through Kansas' process within 60 days of applying.",
      "If Kansas needs more information, PA Compact will email you.",
      "If Kansas confirms you're eligible, PA Compact will email you. Then you can apply for Compact Privileges to practice in other states, and pay their fees.",
    ]);
    await expectNoAxeViolations(container);
  });

  it('writes "Oklahoma\'s" for a state whose name does not end in s', async () => {
    routeReceivedPageRequests({
      "GET /api/me/applications": successResponse([
        { ...SUBMITTED_APPLICATION, sql_state_code: "OK" },
      ]),
    });
    render(<Page />);

    expect(
      await screen.findByText(/through Oklahoma's process within 60 days/),
    ).toBeInTheDocument();
  });

  it("says when the PA resubmitted, and that the state reviews it again", async () => {
    routeReceivedPageRequests({
      "GET /api/me/applications": successResponse([
        {
          ...SUBMITTED_APPLICATION,
          request_note: "Upload your NCCPA certificate.",
          sworn_at: "2026-10-21T15:00:00Z",
        },
      ]),
    });
    render(<Page />);

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "Application resubmitted",
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "You resubmitted it on Oct 21, 2026. Kansas will review it again.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getAllByRole("listitem").map((item) => item.textContent),
    ).toEqual([
      "Kansas reviews your application again.",
      "If you haven't yet, submit to a criminal background check through Kansas' process within 60 days of your application.",
      "If Kansas needs more information, PA Compact will email you.",
      "If Kansas confirms you're eligible, PA Compact will email you. Then you can apply for Compact Privileges to practice in other states, and pay their fees.",
    ]);
  });

  it("says the application cannot be loaded when its state is not listed", async () => {
    routeReceivedPageRequests({
      "GET /api/public/states": successResponse([]),
    });
    render(<Page />);

    expect(
      await screen.findByText(
        "We couldn't load your application. Try again later.",
      ),
    ).toBeInTheDocument();
  });

  it("redirects a PA whose application is still a draft to the first step", async () => {
    routeReceivedPageRequests({
      "GET /api/me/applications": successResponse([makeApplication()]),
    });
    render(<Page />);

    await waitFor(() => expect(replace).toHaveBeenCalledWith("/application"));
  });

  it("says the application cannot be loaded when the API answers 404", async () => {
    routeReceivedPageRequests({
      "GET /api/me/applications": errorResponse("NOT_FOUND", 404),
    });
    render(<Page />);

    expect(
      await screen.findByText(
        "We couldn't load your application. Try again later.",
      ),
    ).toBeInTheDocument();
  });

  // Protects against updating a page that is no longer on screen.
  it.each([
    ["loads", {}],
    ["fails", { "GET /api/me/applications": errorResponse("NOT_FOUND", 404) }],
  ])(
    "renders nothing when the application %s after the page is unmounted",
    async (_, overrides) => {
      routeReceivedPageRequests(overrides);
      const { unmount, container } = render(<Page />);
      unmount();

      await new Promise((resolve) => {
        setTimeout(resolve, 0);
      });

      expect(container).toBeEmptyDOMElement();
    },
  );
});
