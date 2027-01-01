import { render, screen, waitFor, within } from "@testing-library/react";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import type { Dashboard } from "src/lib/application";
import {
  APPLICATION_ID,
  STATES,
  errorResponse,
  successResponse,
} from "src/tests/application";
import { expectNoAxeViolations } from "src/tests/axe";
import { routeFetch } from "src/tests/fetch";
import { giveEveryElementASize } from "src/tests/page";
import { PRIVILEGE_STATES } from "src/tests/privilegeData";
import { answerCurrentSessionAsSignedIn } from "src/tests/signIn";
import PaDashboard from "./PaDashboard";

vi.mock("src/lib/auth");
const routerReplace = vi.fn();
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: routerReplace }),
}));

type ApplicationSummary = Dashboard["applications"][number];
type PrivilegeRequestSummary = Dashboard["privilege_requests"][number];

beforeAll(giveEveryElementASize);

beforeEach(() => {
  vi.clearAllMocks();
  answerCurrentSessionAsSignedIn();
});

/** Makes an application as the dashboard lists it: one Kansas is reviewing, with no history, unless `overrides` says otherwise. */
function makeApplicationSummary(
  overrides: Partial<ApplicationSummary> = {},
): ApplicationSummary {
  return {
    id: APPLICATION_ID,
    kind: "initial",
    status: "submitted",
    qualifying_license_state_code: "KS",
    claimed_license_number: "PA-000123",
    opened_at: "2026-10-14T15:00:00Z",
    decided_at: null,
    withdrawn_at: null,
    eligibility_withdrawn_at: null,
    denial_reason: null,
    denial_reason_detail: null,
    resubmit_by: null,
    timeline: [],
    ...overrides,
  };
}

/** Makes the dashboard of a PA whose one application is under review, so they cannot apply for privileges yet, unless `overrides` says otherwise. */
function makeDashboard(overrides: Partial<Dashboard> = {}): Dashboard {
  return {
    qualifying_license: null,
    applications: [makeApplicationSummary()],
    privileges: [],
    privilege_requests: [],
    primary_action: {
      kind: "apply_for_privileges",
      available: false,
      reasons: ["not_yet_eligible", "application_in_review"],
    },
    ...overrides,
  };
}

/** The dashboard of a PA Kansas found eligible on Oct 20, 2026, who may apply for privileges and has none. */
const ELIGIBLE_PA_DASHBOARD = makeDashboard({
  qualifying_license: {
    state_code: "KS",
    license_number: "PA-000123",
    expires_on: "2027-06-30",
    status: "active",
    verified_at: "2026-10-20T15:00:00Z",
  },
  applications: [
    makeApplicationSummary({
      status: "eligible",
      decided_at: "2026-10-20T15:00:00Z",
    }),
  ],
  primary_action: {
    kind: "apply_for_privileges",
    available: true,
    reasons: [],
  },
});

/**
 * Answers the dashboard's requests. `dashboardOrResponses` is the dashboard to show, or the
 * response or run of responses to give in its place. `routeOverrides` replaces the answer of any
 * other request, such as the list of states.
 */
function routeDashboardRequests(
  dashboardOrResponses: Dashboard | Response | Response[],
  routeOverrides: Record<string, Response> = {},
) {
  const answer =
    dashboardOrResponses instanceof Response ||
    Array.isArray(dashboardOrResponses)
      ? dashboardOrResponses
      : successResponse(dashboardOrResponses);
  return routeFetch({
    "GET /api/me/dashboard": answer,
    "GET /api/public/states": successResponse(STATES),
    ...routeOverrides,
  });
}

/** A request for a privilege in Missouri that the PA has not paid for, so it has not been sent. */
const MISSOURI_REQUEST_AWAITING_PAYMENT: PrivilegeRequestSummary = {
  id: "2c9d1f0e-5b7a-4e8c-9d3f-6a1b2c3d4e5f",
  remote_state_code: "MO",
  status: "pending_payment",
  submitted_at: null,
};

/** Makes a request for a privilege in Oklahoma that was sent on Oct 22, 2026 and is now at `status`. */
function makeOklahomaRequestSentOnOct22(
  status: PrivilegeRequestSummary["status"],
): PrivilegeRequestSummary {
  return {
    id: "8f7e6d5c-4b3a-4c2d-9e1f-0a9b8c7d6e5f",
    remote_state_code: "OK",
    status,
    submitted_at: "2026-10-22T16:00:00Z",
  };
}

/** Shows the dashboard of an eligible PA whose one privilege request is `privilegeRequest`, and waits for it to load. */
async function renderDashboardWithPrivilegeRequest(
  privilegeRequest: PrivilegeRequestSummary,
) {
  routeDashboardRequests(
    { ...ELIGIBLE_PA_DASHBOARD, privilege_requests: [privilegeRequest] },
    { "GET /api/public/states": successResponse(PRIVILEGE_STATES) },
  );
  const view = render(<PaDashboard />);
  await screen.findByRole("heading", { level: 1, name: "Dashboard" });
  return view;
}

describe("the PA dashboard", () => {
  it("shows an application under review, with no way to withdraw it", async () => {
    routeDashboardRequests(makeDashboard());
    const { container } = render(<PaDashboard />);

    expect(
      await screen.findByRole("heading", { level: 1, name: "Dashboard" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Kansas · License PA-000123")).toBeInTheDocument();
    expect(screen.getByText("Under review")).toBeInTheDocument();
    expect(
      screen.getByText(/Sent to Kansas on Oct 14, 2026/),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "Kansas checks your license. If you haven't yet, submit to a criminal background check through Kansas' process within 60 days of your application.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Withdraw application" }),
    ).not.toBeInTheDocument();
    await expectNoAxeViolations(container);
  });

  it("says why the state withdrew an application it asked about, and how to apply again", async () => {
    routeDashboardRequests(
      makeDashboard({
        applications: [
          makeApplicationSummary({
            status: "withdrawn",
            withdrawn_at: "2026-12-14T15:00:00Z",
            resubmit_by: "2026-12-13",
            timeline: [
              {
                kind: "applied",
                status: "submitted",
                happened_at: "2026-10-14T15:00:00Z",
              },
              {
                kind: "info_requested",
                status: "info_requested",
                happened_at: "2026-10-19T15:00:00Z",
                note: "Upload your NCCPA certificate.",
              },
              {
                kind: "withdrawn_by_state",
                status: "withdrawn",
                happened_at: "2026-12-14T15:00:00Z",
              },
            ],
          }),
        ],
      }),
    );
    const { container } = render(<PaDashboard />);

    expect(
      await screen.findByText(/Withdrawn on Dec 14, 2026/),
    ).toBeInTheDocument();
    const reasons = screen
      .getAllByRole("listitem")
      .map((item) => item.textContent);
    expect(reasons).toEqual([
      "Kansas asked you for more information on Oct 19, 2026.",
      "You didn't send it by Dec 13, 2026, 60 days after Kansas received your application, so Kansas withdrew your application as incomplete.",
      "To apply for PA Compact eligibility again, submit a new application.",
    ]);
    expect(
      screen.getByText(
        "Kansas withdrew your application as incomplete after 60 days.",
      ),
    ).toBeInTheDocument();
    await expectNoAxeViolations(container);
  });

  it("tells a PA who withdrew how to apply again", async () => {
    routeDashboardRequests(
      makeDashboard({
        applications: [
          makeApplicationSummary({
            status: "withdrawn",
            withdrawn_at: "2026-10-16T15:00:00Z",
            timeline: [
              {
                kind: "applied",
                status: "submitted",
                happened_at: "2026-10-14T15:00:00Z",
              },
              {
                kind: "withdrawn_by_pa",
                status: "withdrawn",
                happened_at: "2026-10-16T15:00:00Z",
              },
            ],
          }),
        ],
      }),
    );
    render(<PaDashboard />);

    expect(
      await screen.findByText(
        "To apply for PA Compact eligibility again, submit a new application.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.queryByText(/asked you for more information on/),
    ).not.toBeInTheDocument();
  });

  // The API gives a step the kind `withdrawn`, in place of `withdrawn_by_pa` or
  // `withdrawn_by_state`, when its history does not say that the PA or the state withdrew it.
  it("says only that an application was withdrawn when neither the PA nor the state withdrew it", async () => {
    routeDashboardRequests(
      makeDashboard({
        applications: [
          makeApplicationSummary({
            status: "withdrawn",
            withdrawn_at: "2026-10-16T15:00:00Z",
            timeline: [
              {
                kind: "applied",
                status: "submitted",
                happened_at: "2026-10-14T15:00:00Z",
              },
              {
                kind: "withdrawn",
                status: "withdrawn",
                happened_at: "2026-10-16T15:00:00Z",
              },
            ],
          }),
        ],
      }),
    );
    render(<PaDashboard />);

    expect(
      await screen.findByText("Your application to Kansas was withdrawn."),
    ).toBeInTheDocument();
    expect(screen.queryByText(/as incomplete/)).not.toBeInTheDocument();
  });

  it("leaves out the state's request when the timeline has none, even with a last day to resubmit", async () => {
    routeDashboardRequests(
      makeDashboard({
        applications: [
          makeApplicationSummary({
            status: "withdrawn",
            withdrawn_at: "2026-12-14T15:00:00Z",
            resubmit_by: "2026-12-13",
          }),
        ],
      }),
    );
    render(<PaDashboard />);

    expect(
      await screen.findByText(
        "To apply for PA Compact eligibility again, submit a new application.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.queryByText(/asked you for more information on/),
    ).not.toBeInTheDocument();
  });

  it("shows a decision of not eligible, with how to appeal", async () => {
    routeDashboardRequests(
      makeDashboard({
        applications: [
          makeApplicationSummary({
            status: "denied",
            decided_at: "2026-10-20T15:00:00Z",
          }),
        ],
      }),
    );
    render(<PaDashboard />);

    expect(
      await screen.findByText(/Kansas decided on Oct 20, 2026/),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "Kansas found you not eligible. You can appeal to Kansas under its law. To find out how and by when, contact Kansas.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "You can apply again through Kansas or another state where you hold a license.",
      ),
    ).toBeInTheDocument();
  });

  it("tells a PA when a state rescinded their eligibility, that their privileges ended, and how to appeal", async () => {
    routeDashboardRequests(
      makeDashboard({
        applications: [
          makeApplicationSummary({
            status: "eligibility_withdrawn",
            decided_at: "2026-10-20T15:00:00Z",
            eligibility_withdrawn_at: "2026-11-02T15:00:00Z",
            timeline: [
              {
                kind: "eligibility_withdrawn",
                status: "eligibility_withdrawn",
                happened_at: "2026-11-02T15:00:00Z",
              },
            ],
          }),
        ],
      }),
    );
    const { container } = render(<PaDashboard />);

    expect(
      (await screen.findByText("Eligibility rescinded")).closest("p"),
    ).toHaveTextContent(
      "Eligibility rescinded Kansas rescinded your PA Compact eligibility on Nov 2, 2026",
    );
    expect(
      screen.getAllByRole("listitem").map((item) => item.textContent),
    ).toEqual([
      "Any Compact Privileges you held are terminated.",
      "You can appeal to Kansas under its law. To find out how and by when, contact Kansas.",
    ]);
    expect(
      screen.getByRole("cell", {
        name: "Kansas rescinded your PA Compact eligibility.",
      }),
    ).toBeInTheDocument();
    await expectNoAxeViolations(container);
  });

  it("shows an eligible PA their license and when Kansas verified it", async () => {
    routeDashboardRequests(ELIGIBLE_PA_DASHBOARD);
    const { container } = render(<PaDashboard />);

    expect(
      await screen.findByText(
        "Kansas · License PA-000123 · Active · Expires Jun 30, 2027",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Verified by Kansas, Oct 20, 2026/),
    ).toBeInTheDocument();
    await expectNoAxeViolations(container);
  });

  it("tells an eligible PA with no privileges that they have none, with a main button to apply", async () => {
    routeDashboardRequests(ELIGIBLE_PA_DASHBOARD);
    render(<PaDashboard />);

    expect(
      await screen.findByText(/You don't have any Compact Privileges yet/),
    ).toBeInTheDocument();
    const apply = screen.getByRole("link", {
      name: "Apply for Compact Privileges",
    });
    expect([apply.getAttribute("href"), apply.className]).toEqual([
      "/privileges",
      "usa-button",
    ]);
  });

  it("shows a request awaiting payment, with a button to pay", async () => {
    const { container } = await renderDashboardWithPrivilegeRequest(
      MISSOURI_REQUEST_AWAITING_PAYMENT,
    );

    expect(screen.getByRole("region", { name: "Missouri" })).toHaveTextContent(
      "Awaiting payment You haven't paid for this application yet, so it hasn't been sent to Missouri.",
    );
    expect(
      screen.getByRole("link", { name: "Review and pay" }),
    ).toHaveAttribute("href", "/privileges/checkout");
    await expectNoAxeViolations(container);
  });

  it("makes applying for more privileges the secondary button while a request awaits payment", async () => {
    await renderDashboardWithPrivilegeRequest(
      MISSOURI_REQUEST_AWAITING_PAYMENT,
    );

    expect(
      screen.getByRole("link", { name: "Apply for Compact Privileges" }),
    ).toHaveClass("usa-button--outline");
  });

  it("keeps applying for privileges the main button when the only request has been sent", async () => {
    await renderDashboardWithPrivilegeRequest(
      makeOklahomaRequestSentOnOct22("submitted"),
    );

    expect(
      screen.getByRole("link", { name: "Apply for Compact Privileges" }),
    ).not.toHaveClass("usa-button--outline");
  });

  it("offers no button to pay for a request that has been sent", async () => {
    await renderDashboardWithPrivilegeRequest(
      makeOklahomaRequestSentOnOct22("submitted"),
    );

    expect(
      screen.queryByRole("link", { name: "Review and pay" }),
    ).not.toBeInTheDocument();
  });

  it.each([
    ["awaiting payment", MISSOURI_REQUEST_AWAITING_PAYMENT],
    ["denied", makeOklahomaRequestSentOnOct22("denied")],
  ])(
    "does not say the PA has no privileges when a request is %s",
    async (_statusName, privilegeRequest) => {
      await renderDashboardWithPrivilegeRequest(privilegeRequest);

      expect(
        screen.queryByText(/You don't have any Compact Privileges yet/),
      ).not.toBeInTheDocument();
    },
  );

  it("shows no History while the PA's only request has not been sent", async () => {
    await renderDashboardWithPrivilegeRequest(
      MISSOURI_REQUEST_AWAITING_PAYMENT,
    );

    expect(
      screen.queryByRole("heading", { name: "History" }),
    ).not.toBeInTheDocument();
  });

  it("shows a denied request with only its state and status", async () => {
    const { container } = await renderDashboardWithPrivilegeRequest(
      makeOklahomaRequestSentOnOct22("denied"),
    );

    expect(screen.getByRole("region", { name: "Oklahoma" })).toHaveTextContent(
      /^OklahomaDenied$/,
    );
    await expectNoAxeViolations(container);
  });

  it.each(["submitted", "denied", "withdrawn"] as const)(
    "lists when the PA applied in the History for a request that is %s",
    async (status) => {
      await renderDashboardWithPrivilegeRequest(
        makeOklahomaRequestSentOnOct22(status),
      );

      expect(
        screen.getByRole("row", {
          name: "Oct 22, 2026 You applied for a Compact Privilege in Oklahoma.",
        }),
      ).toBeInTheDocument();
    },
  );

  it("shows no section for a withdrawn request, and says the PA has no privileges", async () => {
    await renderDashboardWithPrivilegeRequest(
      makeOklahomaRequestSentOnOct22("withdrawn"),
    );

    expect(
      screen.queryByRole("region", { name: "Oklahoma" }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByText(/You don't have any Compact Privileges yet/),
    ).toBeInTheDocument();
  });

  it('shows a submitted request with when it was sent and what to do while it is reviewed, with "Don\'t practice" in bold', async () => {
    const { container } = await renderDashboardWithPrivilegeRequest(
      makeOklahomaRequestSentOnOct22("submitted"),
    );

    const request = screen.getByRole("region", { name: "Oklahoma" });
    expect(request).toHaveTextContent(
      "Submitted Sent to Oklahoma on Oct 22, 2026",
    );
    expect(
      within(request)
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toEqual([
      "Not issued yet.",
      "Don't practice in Oklahoma until your Compact Privilege shows as active.",
      "Oklahoma may contact you directly for more information. If it does, send it within 60 days after your application for Compact Privilege was submitted, or your application will be withdrawn.",
    ]);
    expect(within(request).getByText("Don't practice").tagName).toBe("STRONG");
    await expectNoAxeViolations(container);
  });

  it("offers no button to apply for privileges while applying is unavailable", async () => {
    routeDashboardRequests({
      ...ELIGIBLE_PA_DASHBOARD,
      primary_action: {
        kind: "apply_for_privileges",
        available: false,
        reasons: ["two_year_bar"],
      },
    });
    render(<PaDashboard />);

    await screen.findByText(/You don't have any Compact Privileges yet/);
    expect(
      screen.queryByRole("link", { name: "Apply for Compact Privileges" }),
    ).not.toBeInTheDocument();
  });

  it("keeps an eligible PA's history under their license and privileges", async () => {
    routeDashboardRequests({
      ...ELIGIBLE_PA_DASHBOARD,
      applications: [
        makeApplicationSummary({
          status: "eligible",
          decided_at: "2026-10-20T15:00:00Z",
          timeline: [
            {
              kind: "applied",
              status: "submitted",
              happened_at: "2026-10-14T15:00:00Z",
              note: null,
            },
            {
              kind: "eligible",
              status: "eligible",
              happened_at: "2026-10-20T15:00:00Z",
              note: null,
            },
          ],
        }),
      ],
    });
    render(<PaDashboard />);

    await screen.findByRole("heading", { name: "History" });
    const headings = screen
      .getAllByRole("heading")
      .map((heading) => heading.textContent);
    expect(headings.indexOf("History")).toBeGreaterThan(
      headings.indexOf("Your Compact Privileges"),
    );
    expect(
      screen.getByText("Kansas confirmed you're eligible."),
    ).toBeInTheDocument();
  });

  it("tells a PA who is barred from applying for two years that they can't apply yet, and does not redirect them", async () => {
    routeDashboardRequests(
      makeDashboard({
        applications: [],
        primary_action: {
          kind: "apply_for_participation",
          available: false,
          reasons: ["two_year_bar"],
        },
      }),
    );
    const { container } = render(<PaDashboard />);

    expect(
      await screen.findByText(/You can't apply to join the PA Compact yet/),
    ).toBeInTheDocument();
    expect(routerReplace).not.toHaveBeenCalled();
    await expectNoAxeViolations(container);
  });

  it("lists the PA's privileges", async () => {
    routeDashboardRequests({
      ...ELIGIBLE_PA_DASHBOARD,
      privileges: [
        {
          id: "9a4b2c1d-0e3f-4a5b-8c7d-6e5f4a3b2c1d",
          remote_state_code: "OK",
          privilege_number: "PA-OK-000001",
          status: "active",
          issued_at: "2026-10-25T15:00:00Z",
          expires_on: "2027-06-30",
          expires_in_days: 230,
          history: [],
        },
      ],
    });
    const { container } = render(<PaDashboard />);

    expect(await screen.findByText(/PA-OK-000001/)).toBeInTheDocument();
    expect(
      screen.queryByText(/You don't have any Compact Privileges yet/),
    ).not.toBeInTheDocument();
    await expectNoAxeViolations(container);
  });

  it.each([
    [
      "an application",
      makeDashboard({
        applications: [
          makeApplicationSummary({ qualifying_license_state_code: "ZZ" }),
        ],
      }),
    ],
    [
      "a privilege",
      {
        ...ELIGIBLE_PA_DASHBOARD,
        privileges: [
          {
            id: "p",
            remote_state_code: "ZZ",
            privilege_number: "PA-ZZ-1",
            status: "active",
            issued_at: "2026-10-25T15:00:00Z",
            expires_on: "2027-06-30",
            expires_in_days: 230,
            history: [],
          },
        ],
      } as Dashboard,
    ],
  ])(
    "says the dashboard cannot be loaded when %s names a state not listed",
    async (_caseName, dashboardShown) => {
      routeDashboardRequests(dashboardShown);
      render(<PaDashboard />);

      expect(
        await screen.findByText(
          "We couldn't load your application. Try again later.",
        ),
      ).toBeInTheDocument();
    },
  );

  it.each([
    ["no application", []],
    ["a draft", [makeApplicationSummary({ status: "draft" })]],
  ])(
    "sends a PA with %s to the application",
    async (_caseName, applications) => {
      routeDashboardRequests(
        makeDashboard({
          applications,
          primary_action: {
            kind: "apply_for_participation",
            available: true,
            reasons: [],
          },
        }),
      );
      render(<PaDashboard />);

      await waitFor(() =>
        expect(routerReplace).toHaveBeenCalledWith("/application"),
      );
      expect(
        screen.queryByRole("heading", { name: "Dashboard" }),
      ).not.toBeInTheDocument();
    },
  );

  it("shows what the state asked for, by when, and the ways to answer it", async () => {
    routeDashboardRequests(
      makeDashboard({
        applications: [
          makeApplicationSummary({
            status: "info_requested",
            resubmit_by: "2026-12-13",
            timeline: [
              {
                kind: "applied",
                status: "submitted",
                happened_at: "2026-10-14T15:00:00Z",
              },
              {
                kind: "info_requested",
                status: "info_requested",
                happened_at: "2026-10-19T15:00:00Z",
                note: "Upload your NCCPA certificate.",
              },
            ],
          }),
        ],
      }),
    );
    const { container } = render(<PaDashboard />);

    expect(
      await screen.findByText(/Kansas asked on Oct 19, 2026/),
    ).toBeInTheDocument();
    expect(screen.getByText("Information requested")).toBeInTheDocument();
    expect(
      screen.getByText("Read Kansas' note, then update your application."),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "You must resubmit it by Dec 13, 2026. If Kansas doesn't have all the requested materials by then, your application is incomplete and Kansas can withdraw it.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "Kansas' note" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Upload your NCCPA certificate."),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Update your application" }),
    ).toHaveAttribute("href", "/application");
    expect(
      screen.queryByRole("button", { name: "Withdraw application" }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByText("Kansas asked you for more information."),
    ).toBeInTheDocument();
    expect(routerReplace).not.toHaveBeenCalled();
    await expectNoAxeViolations(container);
  });

  it("lists every step of every application, newest first", async () => {
    routeDashboardRequests(
      makeDashboard({
        applications: [
          makeApplicationSummary({
            id: "a2",
            timeline: [
              {
                kind: "applied_again",
                status: "submitted",
                happened_at: "2026-10-19T15:00:00Z",
              },
            ],
          }),
          makeApplicationSummary({
            id: "a1",
            status: "withdrawn",
            withdrawn_at: "2026-10-16T15:00:00Z",
            timeline: [
              {
                kind: "applied",
                status: "submitted",
                happened_at: "2026-10-14T15:00:00Z",
              },
              {
                kind: "withdrawn_by_pa",
                status: "withdrawn",
                happened_at: "2026-10-16T15:00:00Z",
              },
            ],
          }),
        ],
      }),
    );
    render(<PaDashboard />);

    expect(
      await screen.findByRole("heading", { name: "History" }),
    ).toBeInTheDocument();
    const rows = screen
      .getAllByRole("row")
      .slice(1)
      .map((row) => row.textContent);
    expect(rows).toEqual([
      "Oct 19, 2026You applied again to Kansas to join the PA Compact.",
      "Oct 16, 2026You withdrew your application from Kansas.",
      "Oct 14, 2026You applied to Kansas to join the PA Compact.",
    ]);
  });

  it("lists a step half a second after another above it, though its time sorts lower as text", async () => {
    routeDashboardRequests(
      makeDashboard({
        applications: [
          makeApplicationSummary({
            status: "withdrawn",
            withdrawn_at: "2026-10-14T15:00:00.500Z",
            timeline: [
              {
                kind: "applied",
                status: "submitted",
                happened_at: "2026-10-14T15:00:00Z",
              },
              {
                kind: "withdrawn_by_pa",
                status: "withdrawn",
                happened_at: "2026-10-14T15:00:00.500Z",
              },
            ],
          }),
        ],
      }),
    );
    render(<PaDashboard />);

    expect(
      await screen.findByRole("heading", { name: "History" }),
    ).toBeInTheDocument();
    const rows = screen
      .getAllByRole("row")
      .slice(1)
      .map((row) => row.textContent);
    expect(rows).toEqual([
      "Oct 14, 2026You withdrew your application from Kansas.",
      "Oct 14, 2026You applied to Kansas to join the PA Compact.",
    ]);
  });

  it("says when the PA resubmitted", async () => {
    routeDashboardRequests(
      makeDashboard({
        applications: [
          makeApplicationSummary({
            timeline: [
              {
                kind: "applied",
                status: "submitted",
                happened_at: "2026-10-14T15:00:00Z",
              },
              {
                kind: "info_requested",
                status: "info_requested",
                happened_at: "2026-10-19T15:00:00Z",
              },
              {
                kind: "resubmitted",
                status: "submitted",
                happened_at: "2026-10-21T15:00:00Z",
              },
            ],
          }),
        ],
      }),
    );
    render(<PaDashboard />);

    expect(
      await screen.findByText(/Resubmitted on Oct 21, 2026/),
    ).toBeInTheDocument();
    expect(
      screen.getByText("You resubmitted your application to Kansas."),
    ).toBeInTheDocument();
  });

  it("shows no History section for an application with an empty timeline", async () => {
    routeDashboardRequests(makeDashboard());
    render(<PaDashboard />);

    expect(await screen.findByText("Under review")).toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: "History" }),
    ).not.toBeInTheDocument();
  });

  it("says the dashboard cannot be loaded when the API answers 404", async () => {
    routeDashboardRequests(errorResponse("NOT_FOUND", 404));
    render(<PaDashboard />);

    expect(
      await screen.findByText(
        "We couldn't load your application. Try again later.",
      ),
    ).toBeInTheDocument();
  });
});
