import { screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { successResponse } from "src/tests/application";
import { STATES } from "src/tests/applicationData";
import { applicationRow, listResponse } from "src/tests/applicationReview";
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
  signInAsStaff();
});

function routeDecided(list: Response) {
  routeFetch({
    "GET /api/me": meResponse("KS"),
    "GET /api/states/KS/applications/decided": list,
    "GET /api/public/states": successResponse(STATES),
  });
}

const ELIGIBLE = applicationRow({
  status: "eligible",
  decided_at: "2026-10-20T17:00:00Z",
});

describe("the decided applications page", () => {
  it("lists a decided application with a link to the PA's record, its decision, and the day it was decided", async () => {
    routeDecided(listResponse([ELIGIBLE]));
    const { container } = renderSignedIn(<Page />);

    const table = await screen.findByRole("table");
    const [, row] = within(table).getAllByRole("row");
    expect(
      within(row)
        .getAllByRole("cell")
        .map((cell) => cell.textContent),
    ).toEqual(["Oct 14, 2026", "Eligible", "Oct 20, 2026"]);
    expect(screen.getByRole("link", { name: "Jordan Sample" })).toHaveAttribute(
      "href",
      "/practitioners/record?id=5f2c8e1a-7b3d-4c9e-8a1f-2d6b4e9c0a37",
    );
    await expectNoAxeViolations(container);
  });

  it("lists a withdrawn application as withdrawn, dated by the day it was withdrawn", async () => {
    routeDecided(
      listResponse([
        applicationRow({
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

  it("says the state has decided none, and links back to the applications to review", async () => {
    routeDecided(listResponse([]));
    renderSignedIn(<Page />);

    expect(
      await screen.findByText("Kansas has not decided any applications yet."),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Back to applications to review" }),
    ).toHaveAttribute("href", "/applications");
  });

  it("says how many applications there are when the state has decided more than the page shows", async () => {
    routeDecided(listResponse([ELIGIBLE], 250));
    renderSignedIn(<Page />);

    expect(
      await screen.findByText("Showing the first 1 of 250 applications."),
    ).toBeInTheDocument();
  });
});
