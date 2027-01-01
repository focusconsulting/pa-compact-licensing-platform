import { screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { STATES, successResponse } from "src/tests/application";
import {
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
  signInAsStaff();
});

/** Answers the page's calls for Kansas staff, with `decidedListResponse` as the decided applications. */
function routeDecidedApplicationsPageRequests(decidedListResponse: Response) {
  routeFetch({
    "GET /api/me": currentUserResponseForStaff("KS"),
    "GET /api/states/KS/applications/decided": decidedListResponse,
    "GET /api/public/states": successResponse(STATES),
  });
}

/** Jordan Sample's application, which Kansas found eligible on October 20, 2026. */
const ELIGIBLE_APPLICATION_ROW = makeApplicationRow({
  practitioner_id: PRACTITIONER_ID,
  status: "eligible",
  decided_at: "2026-10-20T17:00:00Z",
});

describe("the decided applications page", () => {
  it("lists a decided application with a link to the PA's record, its decision, and the day it was decided", async () => {
    routeDecidedApplicationsPageRequests(
      applicationListResponse([ELIGIBLE_APPLICATION_ROW]),
    );
    const { container } = renderSignedIn(<Page />);

    expect(getCellTextsByRow(await screen.findByRole("table"))).toEqual([
      ["Name", "Date submitted", "Decision", "Date decided"],
      ["Jordan Sample", "Oct 14, 2026", "Eligible", "Oct 20, 2026"],
    ]);
    expect(screen.getByRole("link", { name: "Jordan Sample" })).toHaveAttribute(
      "href",
      `/practitioners/record?id=${PRACTITIONER_ID}`,
    );
    await expectNoAxeViolations(container);
  });

  it("lists a withdrawn application as withdrawn, dated by the day it was withdrawn", async () => {
    routeDecidedApplicationsPageRequests(
      applicationListResponse([
        makeApplicationRow({
          status: "withdrawn",
          withdrawn_at: "2026-12-14T17:00:00Z",
        }),
      ]),
    );
    renderSignedIn(<Page />);

    const table = await screen.findByRole("table");
    expect(
      within(table)
        .getAllByRole("cell")
        .map((cell) => cell.textContent),
    ).toEqual(["Oct 14, 2026", "Withdrawn", "Dec 14, 2026"]);
  });

  it("says the state has decided no applications when it has decided none", async () => {
    routeDecidedApplicationsPageRequests(applicationListResponse([]));
    renderSignedIn(<Page />);

    expect(
      await screen.findByText("Kansas has not decided any applications yet."),
    ).toBeInTheDocument();
  });

  it("links back to the applications to review", async () => {
    routeDecidedApplicationsPageRequests(applicationListResponse([]));
    renderSignedIn(<Page />);

    expect(
      await screen.findByRole("link", {
        name: "Back to applications to review",
      }),
    ).toHaveAttribute("href", "/applications");
  });

  it("says how many applications there are when the state has decided more than the page shows", async () => {
    routeDecidedApplicationsPageRequests(
      applicationListResponse([ELIGIBLE_APPLICATION_ROW], 250),
    );
    renderSignedIn(<Page />);

    expect(
      await screen.findByText("Showing the first 1 of 250 applications."),
    ).toBeInTheDocument();
  });
});
