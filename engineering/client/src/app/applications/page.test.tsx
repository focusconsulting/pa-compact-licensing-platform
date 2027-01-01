import { render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { storeReviewNoticeForApplicationList } from "src/lib/reviewNotice";
import {
  APPLICATION_ID,
  errorResponse,
  STATES,
  successResponse,
} from "src/tests/application";
import {
  APPLICATION_ROW_WAITING_ON_THE_PA,
  INCOMPLETE,
  makeApplicationRow,
  applicationListResponse,
  PRACTITIONER_ID,
} from "src/tests/applicationReview";
import { expectNoAxeViolations } from "src/tests/axe";
import { routeFetch } from "src/tests/fetch";
import { getCellTextsByRow } from "src/tests/page";
import {
  currentUserResponseForStaff,
  renderSignedIn,
  signInAsStaff,
} from "src/tests/staff";
import Page from "./page";

vi.mock("src/lib/auth");
vi.mock("src/contexts/AuthContext");
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}));

beforeEach(() => {
  vi.clearAllMocks();
  window.sessionStorage.clear();
  signInAsStaff();
});

/** Answers the page's calls for Kansas staff, with `applicationsListResponse` as the applications to review. */
function routeApplicationsToReviewPageRequests(
  applicationsListResponse: Response,
) {
  routeFetch({
    "GET /api/me": currentUserResponseForStaff("KS"),
    "GET /api/states/KS/applications": applicationsListResponse,
    "GET /api/public/states": successResponse(STATES),
  });
}

/** The accordion button for the steps of an eligibility review. */
const getReviewStepsAccordionButton = () =>
  screen.getByRole("button", {
    name: "How reviewing works for PA Compact eligibility",
  });

describe("the applications to review page", () => {
  it("lists a submitted application with a link to it, the day it was sent, and its age", async () => {
    routeApplicationsToReviewPageRequests(
      applicationListResponse([makeApplicationRow({ id: APPLICATION_ID })]),
    );
    const { container } = renderSignedIn(<Page />);

    expect(
      await screen.findByRole("heading", {
        level: 2,
        name: "Applications for PA Compact eligibility (1)",
      }),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Jordan Sample" })).toHaveAttribute(
      "href",
      `/applications/case?id=${APPLICATION_ID}`,
    );
    expect(getCellTextsByRow(screen.getByRole("table"))).toEqual([
      ["Name", "Date submitted", "Status", "Age"],
      ["Jordan Sample", "Oct 14, 2026", "Submitted", "6 days"],
    ]);
    await expectNoAxeViolations(container);
  });

  it("shows when the state asked and the days the PA has left for an application waiting on the PA", async () => {
    routeApplicationsToReviewPageRequests(
      applicationListResponse([APPLICATION_ROW_WAITING_ON_THE_PA]),
    );
    renderSignedIn(<Page />);

    expect(getCellTextsByRow(await screen.findByRole("table"))).toEqual([
      ["Name", "Date submitted", "Status", "Days left", "Age"],
      [
        "Jordan Sample",
        "Oct 14, 2026",
        "Information requestedYou asked on Oct 19, 2026",
        "55 (to Dec 13, 2026)",
        "5 days",
      ],
    ]);
  });

  it("shows an application as incomplete, with the day the PA's time ended, once the PA has not answered in time", async () => {
    routeApplicationsToReviewPageRequests(
      applicationListResponse([INCOMPLETE]),
    );
    renderSignedIn(<Page />);

    const [, incompleteRow] = getCellTextsByRow(
      await screen.findByRole("table"),
    );
    expect(incompleteRow).toEqual([
      "Jordan Sample",
      "Oct 14, 2026",
      "Incomplete",
      "0 (ended Dec 13, 2026)",
      "61 days",
    ]);
  });

  it("leaves the days-left cell empty for a submitted application listed beside one waiting on the PA", async () => {
    routeApplicationsToReviewPageRequests(
      applicationListResponse([
        makeApplicationRow({ id: "11111111-1111-4111-8111-111111111111" }),
        APPLICATION_ROW_WAITING_ON_THE_PA,
      ]),
    );
    renderSignedIn(<Page />);

    const [, submittedRow] = getCellTextsByRow(
      await screen.findByRole("table"),
    );
    expect(submittedRow).toEqual([
      "Jordan Sample",
      "Oct 14, 2026",
      "Submitted",
      "",
      "6 days",
    ]);
  });

  it("opens the steps of a review when there is an application to review", async () => {
    routeApplicationsToReviewPageRequests(
      applicationListResponse([makeApplicationRow()]),
    );
    renderSignedIn(<Page />);

    await screen.findByRole("table");
    expect(getReviewStepsAccordionButton()).toHaveAttribute(
      "aria-expanded",
      "true",
    );
    expect(
      screen.getByText("Check the license details and all requirements."),
    ).toBeVisible();
  });

  it("keeps the steps of a review closed when there is no application to review", async () => {
    routeApplicationsToReviewPageRequests(applicationListResponse([]));
    renderSignedIn(<Page />);

    await screen.findByText(
      /When a PA chooses Kansas as their State of Qualifying License/,
    );
    expect(getReviewStepsAccordionButton()).toHaveAttribute(
      "aria-expanded",
      "false",
    );
  });

  it("says there are no applications, and shows no table, when the state has none", async () => {
    routeApplicationsToReviewPageRequests(applicationListResponse([]));
    renderSignedIn(<Page />);

    expect(
      await screen.findByText(
        "There are no applications to review. When a PA chooses Kansas as their State of Qualifying License, their application appears in this list.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("shows an empty list of Compact Privilege applications", async () => {
    routeApplicationsToReviewPageRequests(applicationListResponse([]));
    renderSignedIn(<Page />);

    expect(
      await screen.findByRole("heading", {
        level: 2,
        name: "Compact Privilege applications (0)",
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "There are no applications to review. When a PA applies for a Compact Privilege in Kansas, their application appears in this list.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByText("Check Kansas' requirements.")).toBeInTheDocument();
  });

  it("links to the decided applications", async () => {
    routeApplicationsToReviewPageRequests(applicationListResponse([]));
    renderSignedIn(<Page />);

    expect(
      await screen.findByRole("link", { name: "View decided applications" }),
    ).toHaveAttribute("href", "/applications/decided");
  });

  it("says how many applications there are when the state has more than the page shows", async () => {
    routeApplicationsToReviewPageRequests(
      applicationListResponse([makeApplicationRow()], 101),
    );
    renderSignedIn(<Page />);

    expect(
      await screen.findByText("Showing the first 1 of 101 applications."),
    ).toBeInTheDocument();
  });

  it("says above the heading that a request was sent when the user comes from sending one", async () => {
    storeReviewNoticeForApplicationList({
      kind: "requested",
      name: "Jordan Sample",
      answerBy: "2026-12-13",
    });
    routeApplicationsToReviewPageRequests(
      applicationListResponse([APPLICATION_ROW_WAITING_ON_THE_PA]),
    );
    renderSignedIn(<Page />);

    const notice = await screen.findByRole("status");
    expect(notice).toHaveTextContent(
      "Request sent: Jordan SamplePA Compact Commission emailed Jordan Sample. The application waits for Jordan Sample to submit additional requested information, until Dec 13, 2026.",
    );
    expect(
      notice.compareDocumentPosition(screen.getByRole("heading", { level: 1 })),
    ).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
  });

  it("does not say again that a request was sent when the page is opened a second time", async () => {
    storeReviewNoticeForApplicationList({
      kind: "requested",
      name: "Jordan Sample",
      answerBy: "2026-12-13",
    });
    routeApplicationsToReviewPageRequests(
      applicationListResponse([APPLICATION_ROW_WAITING_ON_THE_PA]),
    );
    const firstVisit = renderSignedIn(<Page />);
    await screen.findByRole("status");
    firstVisit.unmount();

    renderSignedIn(<Page />);

    await screen.findByRole("table");
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it.each([
    [
      "eligible",
      "eligible",
      "Decision recorded: Jordan Sample is eligiblePA Compact Commission emailed Jordan Sample the decision and that Jordan Sample can apply for Compact Privileges.",
    ],
    [
      "not eligible",
      "notEligible",
      "Decision recorded: Jordan Sample is not eligiblePA Compact Commission emailed Jordan Sample the decision and that Jordan Sample can appeal to Kansas.",
    ],
  ] as const)(
    "says a decision of %s was recorded, with a link to the PA's record, when the user comes from recording it",
    async (_decision, kind, text) => {
      storeReviewNoticeForApplicationList({
        kind,
        name: "Jordan Sample",
        practitionerId: PRACTITIONER_ID,
        stateName: "Kansas",
      });
      routeApplicationsToReviewPageRequests(applicationListResponse([]));
      renderSignedIn(<Page />);

      const notice = await screen.findByRole("status");
      expect(notice).toHaveTextContent(text);
      expect(
        within(notice).getByRole("link", {
          name: "View Jordan Sample's record",
        }),
      ).toHaveAttribute("href", `/practitioners/record?id=${PRACTITIONER_ID}`);
    },
  );

  it("says an application was withdrawn, with a link to the PA's record, when the user comes from withdrawing one", async () => {
    storeReviewNoticeForApplicationList({
      kind: "withdrawn",
      name: "Jordan Sample",
      practitionerId: "5f2c8e1a-7b3d-4c9e-8a1f-2d6b4e9c0a37",
      answerBy: "2026-12-13",
    });
    routeApplicationsToReviewPageRequests(applicationListResponse([]));
    renderSignedIn(<Page />);

    const notice = await screen.findByRole("status");
    expect(notice).toHaveTextContent(
      "Application withdrawn: Jordan SampleWithdrawn as incomplete: Jordan Sample didn’t send the requested materials by Dec 13, 2026. The PA Compact Commission emailed Jordan Sample.",
    );
    expect(
      within(notice).getByRole("link", { name: "View Jordan Sample's record" }),
    ).toHaveAttribute(
      "href",
      "/practitioners/record?id=5f2c8e1a-7b3d-4c9e-8a1f-2d6b4e9c0a37",
    );
  });

  it("tells Commission staff that only state staff review applications", async () => {
    routeFetch({ "GET /api/me": currentUserResponseForStaff(null) });
    renderSignedIn(<Page />);

    expect(
      await screen.findByText("Only state staff review applications."),
    ).toBeInTheDocument();
  });

  it("says the applications couldn't be loaded when the API refuses", async () => {
    routeFetch({
      "GET /api/me": currentUserResponseForStaff("KS"),
      "GET /api/states/KS/applications": errorResponse("FORBIDDEN", 403),
      "GET /api/public/states": successResponse(STATES),
    });
    renderSignedIn(<Page />);

    expect(
      await screen.findByText("We couldn’t load the applications. Try again."),
    ).toBeInTheDocument();
  });

  it("shows no list of applications while the signed-in user has not loaded", () => {
    routeFetch({ "GET /api/me": errorResponse("USER_NOT_FOUND", 404) });
    render(<Page />);

    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });
});
