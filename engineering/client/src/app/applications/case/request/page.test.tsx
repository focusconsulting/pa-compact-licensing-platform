import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ApplicationCase } from "src/lib/applicationReview";
import { takeReviewNotice } from "src/lib/reviewNotice";
import { errorResponse, successResponse } from "src/tests/application";
import { STATES } from "src/tests/applicationData";
import {
  WAITING_ON_THE_PA,
  applicationCase,
} from "src/tests/applicationReview";
import { expectNoAxeViolations } from "src/tests/axe";
import { requestBodiesSentTo, routeFetch } from "src/tests/fetch";
import { meResponse, renderSignedIn, signInAsStaff } from "src/tests/staff";
import Page from "./page";

const APPLICATION_ID = "3d7e2a91-6b0c-4f58-a2e4-9c1b8f0d5e36";
const CASE_ROUTE = `GET /api/states/KS/applications/${APPLICATION_ID}`;
const REQUEST_ROUTE = `POST /api/states/KS/applications/${APPLICATION_ID}/information-requests`;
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

/** Shows the page to Kansas staff for `application`, with `answer` as the API's reply to a request, and waits for the application's name. */
async function renderRequestPage(
  application: ApplicationCase,
  answer: Response = successResponse(WAITING_ON_THE_PA, 201),
) {
  const fetchSpy = routeFetch({
    "GET /api/me": meResponse("KS"),
    [CASE_ROUTE]: successResponse(application),
    "GET /api/public/states": successResponse(STATES),
    [REQUEST_ROUTE]: answer,
  });
  const view = renderSignedIn(<Page />);
  await screen.findByRole("heading", { level: 1, name: application.name });
  return { ...view, fetchSpy };
}

const noteField = () =>
  screen.getByRole("textbox", { name: /What do you need from Jordan Sample/ });
const send = () =>
  userEvent.click(screen.getByRole("button", { name: "Send request" }));

describe("the ask for more information page", () => {
  it("shows the application above a note field that says when the PA must answer by", async () => {
    const { container } = await renderRequestPage(applicationCase());

    expect(
      screen.getByRole("heading", { level: 2, name: "License details" }),
    ).toBeInTheDocument();
    expect(noteField()).toHaveAccessibleDescription(
      "The PA Compact Commission emails Jordan Sample a link to the application. Jordan Sample sees your note there, not in the email. If Jordan Sample doesn’t resubmit by Dec 13, 2026, your state can withdraw the application. Don’t include background check results.",
    );
    expect(screen.getByRole("link", { name: "Cancel" })).toHaveAttribute(
      "href",
      `/applications/case?id=${APPLICATION_ID}`,
    );
    await expectNoAxeViolations(container);
  });

  it("sends the note, leaves a notice for the list, and goes to the list", async () => {
    const { fetchSpy } = await renderRequestPage(applicationCase());

    await userEvent.type(noteField(), "Please send your transcript.");
    await send();

    await waitFor(() =>
      expect(router.push).toHaveBeenCalledWith("/applications"),
    );
    expect(await requestBodiesSentTo(fetchSpy, REQUEST_ROUTE)).toEqual([
      { note: "Please send your transcript." },
    ]);
    expect(takeReviewNotice()).toEqual({
      kind: "requested",
      name: "Jordan Sample",
      answerBy: "2026-12-13",
    });
  });

  it("asks for a note, and sends nothing, when the note is empty or only spaces", async () => {
    const { fetchSpy } = await renderRequestPage(applicationCase());

    await userEvent.type(noteField(), "   ");
    await send();

    const summary = await screen.findByRole("alert");
    expect(within(summary).getByRole("heading")).toHaveTextContent(
      "There is a problem",
    );
    expect(
      within(summary).getByRole("link", {
        name: "Enter what you need from the PA",
      }),
    ).toHaveAttribute("href", "#requestNote");
    expect(await requestBodiesSentTo(fetchSpy, REQUEST_ROUTE)).toEqual([]);
    expect(router.push).not.toHaveBeenCalled();
  });

  it("says the request couldn't be sent, and lets the user try again, when the API refuses", async () => {
    await renderRequestPage(
      applicationCase(),
      errorResponse("INVALID_TRANSITION", 409),
    );

    await userEvent.type(noteField(), "Please send your transcript.");
    await send();

    expect(
      await screen.findByText(/We couldn’t send your request/),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send request" })).toBeEnabled();
    expect(takeReviewNotice()).toBeNull();
    expect(router.push).not.toHaveBeenCalled();
  });

  it("shows no form to staff who may not ask now", async () => {
    await renderRequestPage(applicationCase({ may_review: false }));

    expect(
      screen.getByText(
        /You can’t ask for more information on this application now/,
      ),
    ).toBeInTheDocument();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  });
});
