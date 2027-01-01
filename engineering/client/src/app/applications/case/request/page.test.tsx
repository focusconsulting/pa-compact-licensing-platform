import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ApplicationCase } from "src/lib/applicationReview";
import { readAndClearReviewNotice } from "src/lib/reviewNotice";
import {
  APPLICATION_ID,
  errorResponse,
  STATES,
  successResponse,
} from "src/tests/application";
import {
  APPLICATION_ROW_WAITING_ON_THE_PA,
  makeApplicationCase,
} from "src/tests/applicationReview";
import { expectNoAxeViolations } from "src/tests/axe";
import { requestBodiesSentTo, routeFetch } from "src/tests/fetch";
import {
  currentUserResponseForStaff,
  renderSignedIn,
  signInAsStaff,
} from "src/tests/staff";
import Page from "./page";

const APPLICATION_ROUTE = `GET /api/states/KS/applications/${APPLICATION_ID}`;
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

/** Shows the page to Kansas staff for `application`, with `requestResponse` as the API's reply to a request, and waits for the application's name. */
async function renderRequestPage(
  application: ApplicationCase,
  requestResponse: Response = successResponse(
    APPLICATION_ROW_WAITING_ON_THE_PA,
    201,
  ),
) {
  const fetchSpy = routeFetch({
    "GET /api/me": currentUserResponseForStaff("KS"),
    [APPLICATION_ROUTE]: successResponse(application),
    "GET /api/public/states": successResponse(STATES),
    [REQUEST_ROUTE]: requestResponse,
  });
  const view = renderSignedIn(<Page />);
  await screen.findByRole("heading", { level: 1, name: application.name });
  return { ...view, fetchSpy };
}

const getNoteField = () =>
  screen.getByRole("textbox", { name: /What do you need from Jordan Sample/ });
const pressSendRequest = () =>
  userEvent.click(screen.getByRole("button", { name: "Send request" }));

describe("the ask for more information page", () => {
  it("shows the application above a note field that says when the PA must answer by", async () => {
    const { container } = await renderRequestPage(makeApplicationCase());

    expect(
      screen.getByRole("heading", { level: 2, name: "License details" }),
    ).toBeInTheDocument();
    expect(getNoteField()).toHaveAccessibleDescription(
      "The PA Compact Commission emails Jordan Sample a link to the application. Jordan Sample sees your note there, not in the email. If Jordan Sample doesn’t resubmit by Dec 13, 2026, your state can withdraw the application. Don’t include background check results.",
    );
    await expectNoAxeViolations(container);
  });

  it("links Cancel back to the application", async () => {
    await renderRequestPage(makeApplicationCase());

    expect(screen.getByRole("link", { name: "Cancel" })).toHaveAttribute(
      "href",
      `/applications/case?id=${APPLICATION_ID}`,
    );
  });

  it("sends the note to the API when Send request is pressed", async () => {
    const { fetchSpy } = await renderRequestPage(makeApplicationCase());

    await userEvent.type(getNoteField(), "Please send your transcript.");
    await pressSendRequest();

    await waitFor(async () =>
      expect(await requestBodiesSentTo(fetchSpy, REQUEST_ROUTE)).toEqual([
        { note: "Please send your transcript." },
      ]),
    );
  });

  it("goes to the list of applications once the request is sent", async () => {
    await renderRequestPage(makeApplicationCase());

    await userEvent.type(getNoteField(), "Please send your transcript.");
    await pressSendRequest();

    await waitFor(() =>
      expect(router.push).toHaveBeenCalledWith("/applications"),
    );
  });

  it("leaves the list of applications a notice with the PA's name and the day to answer by once the request is sent", async () => {
    await renderRequestPage(
      makeApplicationCase({
        name: "Jordan Sample",
        answer_by_if_asked: "2026-12-13",
      }),
    );

    await userEvent.type(getNoteField(), "Please send your transcript.");
    await pressSendRequest();

    await waitFor(() => expect(router.push).toHaveBeenCalled());
    expect(readAndClearReviewNotice()).toEqual({
      kind: "requested",
      name: "Jordan Sample",
      answerBy: "2026-12-13",
    });
  });

  it.each([
    ["empty", ""],
    ["only spaces", "   "],
  ])(
    "asks for a note, and sends nothing, when the note is %s",
    async (_caseName, note) => {
      const { fetchSpy } = await renderRequestPage(makeApplicationCase());

      fireEvent.change(getNoteField(), { target: { value: note } });
      await pressSendRequest();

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
    },
  );

  it("says the request couldn't be sent, and lets the user try again, when the API refuses", async () => {
    await renderRequestPage(
      makeApplicationCase(),
      errorResponse("INVALID_TRANSITION", 409),
    );

    await userEvent.type(getNoteField(), "Please send your transcript.");
    await pressSendRequest();

    expect(
      await screen.findByText(/We couldn’t send your request/),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send request" })).toBeEnabled();
    expect(readAndClearReviewNotice()).toBeNull();
    expect(router.push).not.toHaveBeenCalled();
  });

  it("shows no form to staff who may not ask now", async () => {
    await renderRequestPage(makeApplicationCase({ may_review: false }));

    expect(
      screen.getByText(
        /You can’t ask for more information on this application now/,
      ),
    ).toBeInTheDocument();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  });
});
