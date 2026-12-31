import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  STATES,
  errorResponse,
  makeApplication,
  successResponse,
} from "src/tests/application";
import { expectNoAxeViolations } from "src/tests/axe";
import { routeFetch } from "src/tests/fetch";
import {
  letAnsweredRequestsFinish,
  makePendingResponse,
} from "src/tests/pendingResponse";
import { signInAsPa } from "src/tests/signIn";
import Page from "./page";

vi.mock("src/lib/auth");
vi.mock("src/contexts/AuthContext");
const routerPush = vi.fn();
const routerReplace = vi.fn();
// The same object each render, as Next.js gives, so the page loads once. A test that needs the
// page to load a second time replaces it.
let router = { push: routerPush, replace: routerReplace };
vi.mock("next/navigation", () => ({ useRouter: () => router }));

const APPLICATIONS_ROUTE = "GET /api/me/applications";

/** An application the PA sent to Kansas on Oct 14, 2026. */
const SUBMITTED_APPLICATION = makeApplication({
  status: "submitted",
  opened_at: "2026-10-14T15:00:00Z",
});

beforeEach(() => {
  vi.clearAllMocks();
  signInAsPa();
});

/** Answers the page's requests with a submitted application and the list of states. `routeOverrides` replaces the answer of either request. */
function routeReceivedPageRequests(
  routeOverrides: Parameters<typeof routeFetch>[0] = {},
) {
  return routeFetch({
    [APPLICATIONS_ROUTE]: successResponse([SUBMITTED_APPLICATION]),
    "GET /api/public/states": successResponse(STATES),
    ...routeOverrides,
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
      [APPLICATIONS_ROUTE]: successResponse([
        { ...SUBMITTED_APPLICATION, qualifying_license_state_code: "OK" },
      ]),
    });
    render(<Page />);

    expect(
      await screen.findByText(/through Oklahoma's process within 60 days/),
    ).toBeInTheDocument();
  });

  it("says when the PA resubmitted, and that the state reviews it again", async () => {
    routeReceivedPageRequests({
      [APPLICATIONS_ROUTE]: successResponse([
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
      [APPLICATIONS_ROUTE]: successResponse([makeApplication()]),
    });
    render(<Page />);

    await waitFor(() =>
      expect(routerReplace).toHaveBeenCalledWith("/application"),
    );
  });

  it("says the application cannot be loaded when the API answers 404", async () => {
    routeReceivedPageRequests({
      [APPLICATIONS_ROUTE]: errorResponse("NOT_FOUND", 404),
    });
    render(<Page />);

    expect(
      await screen.findByText(
        "We couldn't load your application. Try again later.",
      ),
    ).toBeInTheDocument();
  });

  // Protects against an earlier load, answered late, replacing what a later load showed.
  it.each([
    [
      "is answered with an application to Oklahoma",
      successResponse([
        { ...SUBMITTED_APPLICATION, qualifying_license_state_code: "OK" },
      ]),
    ],
    ["fails", errorResponse("NOT_FOUND", 404)],
  ])(
    "keeps showing the second load's application to Kansas, with no error, when the first load %s after it",
    async (_howTheFirstLoadEnds, firstLoadAnswer) => {
      const firstLoad = makePendingResponse();
      routeReceivedPageRequests({
        [APPLICATIONS_ROUTE]: [
          firstLoad.waitForAnswer,
          successResponse([SUBMITTED_APPLICATION]),
        ],
      });
      const { rerender } = render(<Page />);
      router = { push: routerPush, replace: routerReplace };
      rerender(<Page />);
      await screen.findByText(
        "You applied on Oct 14, 2026. Kansas will review it next.",
      );

      firstLoad.answerWith(firstLoadAnswer);
      await letAnsweredRequestsFinish();

      expect(
        screen.getByText(
          "You applied on Oct 14, 2026. Kansas will review it next.",
        ),
      ).toBeInTheDocument();
      expect(
        screen.queryByText(
          "We couldn't load your application. Try again later.",
        ),
      ).toBeNull();
    },
  );
});
