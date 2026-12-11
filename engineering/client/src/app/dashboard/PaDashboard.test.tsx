import { render, screen, waitFor } from "@testing-library/react";
import type { CognitoUserSession } from "amazon-cognito-identity-js";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import { getCurrentSession } from "src/lib/auth";
import type { Dashboard } from "src/lib/application";
import { APPLICATION_ID, STATES, failure, ok } from "src/tests/application";
import { expectNoAxeViolations } from "src/tests/axe";
import { routeFetch } from "src/tests/fetch";
import PaDashboard from "./PaDashboard";

vi.mock("src/lib/auth");
const replace = vi.fn();
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace }),
}));

type Summary = Dashboard["applications"][number];

// The withdraw modal's focus trap counts an element as visible only if it has layout, which jsdom never gives.
beforeAll(() => {
  vi.spyOn(Element.prototype, "getClientRects").mockReturnValue([
    {},
  ] as unknown as DOMRectList);
});

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(getCurrentSession).mockResolvedValue({
    getIdToken: () => ({ getJwtToken: () => "valid-token" }),
  } as CognitoUserSession);
});

function summary(overrides: Partial<Summary> = {}): Summary {
  return {
    id: APPLICATION_ID,
    kind: "initial",
    status: "submitted",
    sql_state_code: "KS",
    claimed_license_number: "PA-000123",
    opened_at: "2026-10-14T15:00:00Z",
    decided_at: null,
    withdrawn_at: null,
    denial_reason: null,
    denial_reason_detail: null,
    resubmit_by: null,
    timeline: [],
    ...overrides,
  };
}

function dashboard(overrides: Partial<Dashboard> = {}): Dashboard {
  return {
    qualifying_license: null,
    applications: [summary()],
    privileges: [],
    primary_action: {
      kind: "apply_for_privileges",
      available: false,
      reasons: ["not_yet_eligible", "application_in_review"],
    },
    ...overrides,
  };
}

const ELIGIBLE = dashboard({
  qualifying_license: {
    state_code: "KS",
    license_number: "PA-000123",
    expires_on: "2027-06-30",
    status: "active",
    verified_at: "2026-10-20T15:00:00Z",
  },
  applications: [
    summary({ status: "eligible", decided_at: "2026-10-20T15:00:00Z" }),
  ],
  primary_action: {
    kind: "apply_for_privileges",
    available: true,
    reasons: [],
  },
});

function answers(shown: Dashboard | Response | Response[], overrides = {}) {
  const answer =
    shown instanceof Response || Array.isArray(shown) ? shown : ok(shown);
  return routeFetch({
    "GET /api/me/dashboard": answer,
    "GET /api/public/states": ok(STATES),
    ...overrides,
  });
}

describe("the PA dashboard", () => {
  it("shows an application under review, with no way to withdraw it", async () => {
    answers(dashboard());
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
    answers(
      dashboard({
        applications: [
          summary({
            status: "withdrawn",
            withdrawn_at: "2026-12-14T15:00:00Z",
            resubmit_by: "2026-12-13",
            timeline: [
              {
                kind: "applied",
                status: "submitted",
                at: "2026-10-14T15:00:00Z",
              },
              {
                kind: "info_requested",
                status: "info_requested",
                at: "2026-10-19T15:00:00Z",
                note: "Upload your NCCPA certificate.",
              },
              {
                kind: "withdrawn_by_state",
                status: "withdrawn",
                at: "2026-12-14T15:00:00Z",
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
    answers(
      dashboard({
        applications: [
          summary({
            status: "withdrawn",
            withdrawn_at: "2026-10-16T15:00:00Z",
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

  it("says only that an application was withdrawn when neither the PA nor the state withdrew it", async () => {
    answers(
      dashboard({
        applications: [
          summary({
            status: "withdrawn",
            withdrawn_at: "2026-10-16T15:00:00Z",
            timeline: [
              {
                kind: "applied",
                status: "submitted",
                at: "2026-10-14T15:00:00Z",
              },
              {
                kind: "withdrawn",
                status: "withdrawn",
                at: "2026-10-16T15:00:00Z",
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
    answers(
      dashboard({
        applications: [
          summary({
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
    answers(
      dashboard({
        applications: [
          summary({ status: "denied", decided_at: "2026-10-20T15:00:00Z" }),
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

  it("shows when a state withdrew eligibility", async () => {
    answers(
      dashboard({
        applications: [
          summary({
            status: "eligibility_withdrawn",
            decided_at: "2026-10-20T15:00:00Z",
          }),
        ],
      }),
    );
    render(<PaDashboard />);

    expect(
      await screen.findByText("Eligibility withdrawn"),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Kansas decided on Oct 20, 2026/),
    ).toBeInTheDocument();
  });

  it("shows an eligible PA their license and the way to apply for privileges", async () => {
    answers(ELIGIBLE);
    const { container } = render(<PaDashboard />);

    expect(
      await screen.findByText(
        "Kansas · License PA-000123 · Active · Expires Jun 30, 2027",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Verified by Kansas, Oct 20, 2026/),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/You don't have any Compact Privileges yet/),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("link", { name: "Apply for Compact Privileges" }),
    ).not.toBeInTheDocument();
    await expectNoAxeViolations(container);
  });

  it("keeps an eligible PA's history under their license and privileges", async () => {
    answers({
      ...ELIGIBLE,
      applications: [
        summary({
          status: "eligible",
          decided_at: "2026-10-20T15:00:00Z",
          timeline: [
            {
              kind: "applied",
              status: "submitted",
              at: "2026-10-14T15:00:00Z",
              note: null,
            },
            {
              kind: "eligible",
              status: "eligible",
              at: "2026-10-20T15:00:00Z",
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

  it("tells a barred PA they can't apply yet, rather than sending them to apply", async () => {
    answers(
      dashboard({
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
    expect(replace).not.toHaveBeenCalled();
    await expectNoAxeViolations(container);
  });

  it("lists the PA's privileges", async () => {
    answers({
      ...ELIGIBLE,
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
      dashboard({ applications: [summary({ sql_state_code: "ZZ" })] }),
    ],
    [
      "a privilege",
      {
        ...ELIGIBLE,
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
    async (_, shown) => {
      answers(shown);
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
    ["a draft", [summary({ status: "draft" })]],
  ])("sends a PA with %s to the application", async (_, applications) => {
    answers(
      dashboard({
        applications,
        primary_action: {
          kind: "apply_for_participation",
          available: true,
          reasons: [],
        },
      }),
    );
    render(<PaDashboard />);

    await waitFor(() => expect(replace).toHaveBeenCalledWith("/application"));
    expect(
      screen.queryByRole("heading", { name: "Dashboard" }),
    ).not.toBeInTheDocument();
  });

  it("shows what the state asked for, by when, and the ways to answer it", async () => {
    answers(
      dashboard({
        applications: [
          summary({
            status: "info_requested",
            resubmit_by: "2026-12-13",
            timeline: [
              {
                kind: "applied",
                status: "submitted",
                at: "2026-10-14T15:00:00Z",
              },
              {
                kind: "info_requested",
                status: "info_requested",
                at: "2026-10-19T15:00:00Z",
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
    expect(replace).not.toHaveBeenCalled();
    await expectNoAxeViolations(container);
  });

  it("lists every step of every application, newest first", async () => {
    answers(
      dashboard({
        applications: [
          summary({
            id: "a2",
            timeline: [
              {
                kind: "applied_again",
                status: "submitted",
                at: "2026-10-19T15:00:00Z",
              },
            ],
          }),
          summary({
            id: "a1",
            status: "withdrawn",
            withdrawn_at: "2026-10-16T15:00:00Z",
            timeline: [
              {
                kind: "applied",
                status: "submitted",
                at: "2026-10-14T15:00:00Z",
              },
              {
                kind: "withdrawn_by_pa",
                status: "withdrawn",
                at: "2026-10-16T15:00:00Z",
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

  it("says when the PA resubmitted", async () => {
    answers(
      dashboard({
        applications: [
          summary({
            timeline: [
              {
                kind: "applied",
                status: "submitted",
                at: "2026-10-14T15:00:00Z",
              },
              {
                kind: "info_requested",
                status: "info_requested",
                at: "2026-10-19T15:00:00Z",
              },
              {
                kind: "resubmitted",
                status: "submitted",
                at: "2026-10-21T15:00:00Z",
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

  it("has no history before the state has an application", async () => {
    answers(dashboard());
    render(<PaDashboard />);

    expect(await screen.findByText("Under review")).toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: "History" }),
    ).not.toBeInTheDocument();
  });

  it("says when the dashboard cannot be loaded", async () => {
    answers(failure("NOT_FOUND", 404));
    render(<PaDashboard />);

    expect(
      await screen.findByText(
        "We couldn't load your application. Try again later.",
      ),
    ).toBeInTheDocument();
  });

  it.each([
    ["loads", ok(dashboard())],
    ["fails", failure("NOT_FOUND", 404)],
  ])("ignores what %s after the PA has left", async (_, answer) => {
    answers(answer);
    const { unmount, container } = render(<PaDashboard />);
    unmount();

    await new Promise((resolve) => {
      setTimeout(resolve, 0);
    });

    expect(container).toBeEmptyDOMElement();
  });
});
