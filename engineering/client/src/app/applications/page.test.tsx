import { render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { leaveReviewNotice } from "src/lib/reviewNotice";
import { errorResponse, successResponse } from "src/tests/application";
import { STATES } from "src/tests/applicationData";
import {
  INCOMPLETE,
  WAITING_ON_THE_PA,
  applicationRow,
  listResponse,
} from "src/tests/applicationReview";
import { expectNoAxeViolations } from "src/tests/axe";
import { routeFetch } from "src/tests/fetch";
import { meResponse, renderSignedIn, signInAsStaff } from "src/tests/staff";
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

/** Answers the page's calls for Kansas staff, with `list` as the applications to review. */
function routeQueue(list: Response) {
  routeFetch({
    "GET /api/me": meResponse("KS"),
    "GET /api/states/KS/applications": list,
    "GET /api/public/states": successResponse(STATES),
  });
}

/** The text of each cell in the list's one data row. */
async function cellsOfTheOnlyRow() {
  const table = await screen.findByRole("table");
  const [, row] = within(table).getAllByRole("row");
  return within(row)
    .getAllByRole("cell")
    .map((cell) => cell.textContent);
}

/** The accordion button for the steps of an eligibility review. */
const howEligibilityWorks = () =>
  screen.getByRole("button", {
    name: "How reviewing works for PA Compact eligibility",
  });

describe("the applications to review page", () => {
  it("lists a submitted application with a link to it, the day it was sent, and its age", async () => {
    routeQueue(listResponse([applicationRow()]));
    const { container } = renderSignedIn(<Page />);

    expect(
      await screen.findByRole("heading", {
        level: 2,
        name: "Applications for PA Compact eligibility (1)",
      }),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Jordan Sample" })).toHaveAttribute(
      "href",
      "/applications/case?id=3d7e2a91-6b0c-4f58-a2e4-9c1b8f0d5e36",
    );
    expect(await cellsOfTheOnlyRow()).toEqual([
      "Oct 14, 2026",
      "Submitted",
      "6 days",
    ]);
    await expectNoAxeViolations(container);
  });

  it("shows when the state asked and the days the PA has left for an application waiting on the PA", async () => {
    routeQueue(listResponse([WAITING_ON_THE_PA]));
    renderSignedIn(<Page />);

    expect(await cellsOfTheOnlyRow()).toEqual([
      "Oct 14, 2026",
      "Information requestedYou asked on Oct 19, 2026",
      "55 (to Dec 13, 2026)",
      "5 days",
    ]);
  });

  it("shows an application as incomplete, with the day the PA's time ended, once the PA has not answered in time", async () => {
    routeQueue(listResponse([INCOMPLETE]));
    renderSignedIn(<Page />);

    expect(await cellsOfTheOnlyRow()).toEqual([
      "Oct 14, 2026",
      "Incomplete",
      "0 (ended Dec 13, 2026)",
      "61 days",
    ]);
  });

  it("leaves the days-left cell empty for a submitted application listed beside one waiting on the PA", async () => {
    routeQueue(
      listResponse([
        applicationRow({ id: "11111111-1111-4111-8111-111111111111" }),
        WAITING_ON_THE_PA,
      ]),
    );
    renderSignedIn(<Page />);

    const table = await screen.findByRole("table");
    const [, submittedRow] = within(table).getAllByRole("row");
    expect(
      within(submittedRow)
        .getAllByRole("cell")
        .map((cell) => cell.textContent),
    ).toEqual(["Oct 14, 2026", "Submitted", "", "6 days"]);
  });

  it("opens the steps of a review when there is an application to review", async () => {
    routeQueue(listResponse([applicationRow()]));
    renderSignedIn(<Page />);

    await screen.findByRole("table");
    expect(howEligibilityWorks()).toHaveAttribute("aria-expanded", "true");
    expect(
      screen.getByText("Check the license details and all requirements."),
    ).toBeVisible();
  });

  it("says there are no applications, with the steps closed, when the state has none", async () => {
    routeQueue(listResponse([]));
    renderSignedIn(<Page />);

    expect(
      await screen.findByText(
        "There are no applications to review. When a PA chooses Kansas as their State of Qualifying License, their application appears in this list.",
      ),
    ).toBeInTheDocument();
    expect(howEligibilityWorks()).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("shows an empty list of Compact Privilege applications and a link to the decided applications", async () => {
    routeQueue(listResponse([]));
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
    expect(
      screen.getByRole("link", { name: "View decided applications" }),
    ).toHaveAttribute("href", "/applications/decided");
  });

  it("says how many applications there are when the state has more than the page shows", async () => {
    routeQueue(listResponse([applicationRow()], 101));
    renderSignedIn(<Page />);

    expect(
      await screen.findByText("Showing the first 1 of 101 applications."),
    ).toBeInTheDocument();
  });

  it("says once, above the heading, that a request was sent when the user comes from sending one", async () => {
    leaveReviewNotice({
      kind: "requested",
      name: "Jordan Sample",
      answerBy: "2026-12-13",
    });
    routeQueue(listResponse([WAITING_ON_THE_PA]));
    const first = renderSignedIn(<Page />);

    const notice = await screen.findByRole("status");
    expect(notice).toHaveTextContent(
      "Request sent: Jordan SamplePA Compact Commission emailed Jordan Sample. The application waits for Jordan Sample to submit additional requested information, until Dec 13, 2026.",
    );
    expect(
      notice.compareDocumentPosition(screen.getByRole("heading", { level: 1 })),
    ).toBe(Node.DOCUMENT_POSITION_FOLLOWING);

    first.unmount();
    renderSignedIn(<Page />);
    await screen.findByRole("table");
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it.each([
    [
      "eligible",
      "Decision recorded: Jordan Sample is eligiblePA Compact Commission emailed Jordan Sample the decision and that Jordan Sample can apply for Compact Privileges.",
    ],
    [
      "notEligible",
      "Decision recorded: Jordan Sample is not eligiblePA Compact Commission emailed Jordan Sample the decision and that Jordan Sample can appeal to Kansas.",
    ],
  ] as const)(
    "says a decision of %s was recorded, with a link to the PA's record",
    async (kind, text) => {
      leaveReviewNotice({
        kind,
        name: "Jordan Sample",
        practitionerId: "5f2c8e1a-7b3d-4c9e-8a1f-2d6b4e9c0a37",
        stateName: "Kansas",
      });
      routeQueue(listResponse([]));
      renderSignedIn(<Page />);

      const notice = await screen.findByRole("status");
      expect(notice).toHaveTextContent(text);
      expect(
        within(notice).getByRole("link", {
          name: "View Jordan Sample's record",
        }),
      ).toHaveAttribute(
        "href",
        "/practitioners/record?id=5f2c8e1a-7b3d-4c9e-8a1f-2d6b4e9c0a37",
      );
    },
  );

  it("says an application was withdrawn, with a link to the PA's record, when the user comes from withdrawing one", async () => {
    leaveReviewNotice({
      kind: "withdrawn",
      name: "Jordan Sample",
      practitionerId: "5f2c8e1a-7b3d-4c9e-8a1f-2d6b4e9c0a37",
      answerBy: "2026-12-13",
    });
    routeQueue(listResponse([]));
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
    routeFetch({ "GET /api/me": meResponse(null) });
    renderSignedIn(<Page />);

    expect(
      await screen.findByText("Only state staff review applications."),
    ).toBeInTheDocument();
  });

  it("says the applications couldn't be loaded when the API refuses", async () => {
    routeFetch({
      "GET /api/me": meResponse("KS"),
      "GET /api/states/KS/applications": errorResponse("FORBIDDEN", 403),
      "GET /api/public/states": successResponse(STATES),
    });
    renderSignedIn(<Page />);

    expect(
      await screen.findByText("We couldn’t load the applications. Try again."),
    ).toBeInTheDocument();
  });

  it("shows nothing but the page until someone is signed in", () => {
    routeFetch({ "GET /api/me": errorResponse("USER_NOT_FOUND", 404) });
    render(<Page />);

    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });
});
