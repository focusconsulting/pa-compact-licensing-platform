import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ApplicationCase } from "src/lib/applicationReview";
import { readAndClearReviewNotice } from "src/lib/reviewNotice";
import { errorResponse, successResponse } from "src/tests/application";
import { STATES } from "src/tests/applicationData";
import {
  makeApplicationRow,
  incompleteCase,
} from "src/tests/applicationReview";
import { expectNoAxeViolations } from "src/tests/axe";
import { routeFetch } from "src/tests/fetch";
import {
  currentUserResponseForStaff,
  renderSignedIn,
  signInAsStaff,
} from "src/tests/staff";
import Page from "./page";

const APPLICATION_ID = "3d7e2a91-6b0c-4f58-a2e4-9c1b8f0d5e36";
const CASE_ROUTE = `GET /api/states/KS/applications/${APPLICATION_ID}`;
const WITHDRAW_ROUTE = `POST /api/states/KS/applications/${APPLICATION_ID}/withdraw`;
const router = vi.hoisted(() => ({ push: vi.fn() }));

vi.mock("src/lib/auth");
vi.mock("src/contexts/AuthContext");
vi.mock("next/navigation", () => ({
  useRouter: () => router,
  useSearchParams: () => ({ get: () => APPLICATION_ID }),
}));

beforeEach(() => {
  vi.clearAllMocks();
  window.sessionStorage.clear();
  signInAsStaff();
});

/** Shows the page to Kansas staff for `application`, with `answer` as the API's reply to a withdrawal, and waits for the page's question. */
async function renderWithdrawPage(
  application: ApplicationCase = incompleteCase(),
  answer: Response = successResponse(
    makeApplicationRow({
      status: "withdrawn",
      withdrawn_at: "2026-12-14T17:00:00Z",
    }),
  ),
) {
  routeFetch({
    "GET /api/me": currentUserResponseForStaff("KS"),
    [CASE_ROUTE]: successResponse(application),
    "GET /api/public/states": successResponse(STATES),
    [WITHDRAW_ROUTE]: answer,
  });
  const view = renderSignedIn(<Page />);
  await screen.findByRole("heading", {
    level: 1,
    name: "Withdraw Jordan Sample's application?",
  });
  return view;
}

const withdrawButton = () =>
  screen.getByRole("button", { name: "Withdraw application" });

describe("the withdraw application page", () => {
  it("says why the application is incomplete and what withdrawing does, with a way back to it", async () => {
    const { container } = await renderWithdrawPage();

    expect(
      screen.getByText(
        "Jordan Sample didn’t send the requested materials by Dec 13, 2026, so the application is incomplete. The PA Compact Commission will email Jordan Sample that it was withdrawn. To apply again, Jordan Sample must submit a new application.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Cancel" })).toHaveAttribute(
      "href",
      `/applications/case?id=${APPLICATION_ID}`,
    );
    await expectNoAxeViolations(container);
  });

  it("withdraws the application, leaves a notice for the list, and goes to the list", async () => {
    await renderWithdrawPage();

    await userEvent.click(withdrawButton());

    await waitFor(() =>
      expect(router.push).toHaveBeenCalledWith("/applications"),
    );
    expect(readAndClearReviewNotice()).toEqual({
      kind: "withdrawn",
      name: "Jordan Sample",
      practitionerId: "5f2c8e1a-7b3d-4c9e-8a1f-2d6b4e9c0a37",
      answerBy: "2026-12-13",
    });
  });

  it("says the application couldn't be withdrawn, and lets the user try again, when the API refuses", async () => {
    await renderWithdrawPage(
      incompleteCase(),
      errorResponse("INVALID_TRANSITION", 409),
    );

    await userEvent.click(withdrawButton());

    expect(
      await screen.findByText(/We couldn’t withdraw the application/),
    ).toBeInTheDocument();
    expect(withdrawButton()).toBeEnabled();
    expect(readAndClearReviewNotice()).toBeNull();
    expect(router.push).not.toHaveBeenCalled();
  });

  it("shows no button, and a way back, to staff who may not withdraw the application now", async () => {
    await renderWithdrawPage(incompleteCase({ may_withdraw: false }));

    expect(
      screen.getByText(/You can’t withdraw this application now/),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Withdraw application" }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Back to the application" }),
    ).toHaveAttribute("href", `/applications/case?id=${APPLICATION_ID}`);
  });

  it("says the application wasn't found when the state has none with this ID", async () => {
    routeFetch({
      "GET /api/me": currentUserResponseForStaff("KS"),
      [CASE_ROUTE]: errorResponse("NOT_FOUND", 404),
      "GET /api/public/states": successResponse(STATES),
    });
    renderSignedIn(<Page />);

    expect(
      await screen.findByText(/We couldn’t find this application/),
    ).toBeInTheDocument();
  });
});
