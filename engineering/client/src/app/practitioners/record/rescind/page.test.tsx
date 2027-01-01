import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { PractitionerRecord } from "src/lib/practitionerRecord";
import { takeRescissionNotice } from "src/lib/rescissionNotice";
import { errorResponse, successResponse } from "src/tests/application";
import { STATES } from "src/tests/applicationData";
import { makeApplicationRow } from "src/tests/applicationReview";
import { expectNoAxeViolations } from "src/tests/axe";
import { requestBodiesSentTo, routeFetch } from "src/tests/fetch";
import {
  makePractitionerRecord,
  makeRecordApplication,
} from "src/tests/practitionerRecord";
import {
  currentUserResponseForStaff,
  renderSignedIn,
  signInAsStaff,
} from "src/tests/staff";
import Page from "./page";

const PRACTITIONER_ID = "5f2c8e1a-7b3d-4c9e-8a1f-2d6b4e9c0a37";
const RECORD_HREF = `/practitioners/record?id=${PRACTITIONER_ID}`;
const RECORD_ROUTE = `GET /api/states/KS/practitioners/${PRACTITIONER_ID}`;
const RESCIND_ROUTE =
  "POST /api/states/KS/applications/3d7e2a91-6b0c-4f58-a2e4-9c1b8f0d5e36/withdraw-eligibility";
const ELIGIBLE_RECORD = makePractitionerRecord({
  application: makeRecordApplication({ may_withdraw_eligibility: true }),
});
const router = vi.hoisted(() => ({ push: vi.fn() }));

vi.mock("src/lib/auth");
vi.mock("src/contexts/AuthContext");
vi.mock("next/navigation", () => ({
  useRouter: () => router,
  useSearchParams: () => ({ get: () => PRACTITIONER_ID }),
}));

beforeEach(() => {
  vi.clearAllMocks();
  window.sessionStorage.clear();
  signInAsStaff();
});

/** Shows the page to Kansas staff for `record`, with `answer` as the API's reply to a rescission, and waits for the page's question. */
async function renderRescindPage(
  record: PractitionerRecord = ELIGIBLE_RECORD,
  answer: Response = successResponse({
    ...makeApplicationRow({ status: "eligibility_withdrawn" }),
    privilege_state_codes: ["OK"],
  }),
) {
  const fetchSpy = routeFetch({
    "GET /api/me": currentUserResponseForStaff("KS"),
    [RECORD_ROUTE]: successResponse(record),
    "GET /api/public/states": successResponse(STATES),
    [RESCIND_ROUTE]: answer,
  });
  const view = renderSignedIn(<Page />);
  await screen.findByRole("heading", {
    level: 1,
    name: "Rescind Jordan Sample's eligibility?",
  });
  return { ...view, fetchSpy };
}

const reasonField = () => screen.getByRole("textbox", { name: /^Reason/ });
const rescindButton = () =>
  screen.getByRole("button", { name: "Rescind eligibility" });

describe("the rescind eligibility page", () => {
  it("says what rescinding does and asks for a reason, with a way back to the record", async () => {
    const { container } = await renderRescindPage();

    expect(
      screen.getByText(
        "Any Compact Privileges Jordan Sample holds are terminated. PA Compact Commission emails Jordan Sample and the states where Jordan Sample holds one. Jordan Sample can appeal to Kansas under its law and rules.",
      ),
    ).toBeInTheDocument();
    expect(reasonField()).toHaveAccessibleDescription(
      "Why Jordan Sample no longer meets the PA Compact’s eligibility requirements. Don’t include background check results.",
    );
    expect(screen.getByRole("link", { name: "Cancel" })).toHaveAttribute(
      "href",
      RECORD_HREF,
    );
    await expectNoAxeViolations(container);
  });

  it("sends the reason, leaves a notice for the record, and goes to the record", async () => {
    const { fetchSpy } = await renderRescindPage();

    await userEvent.type(reasonField(), "The license was suspended.");
    await userEvent.click(rescindButton());

    await waitFor(() => expect(router.push).toHaveBeenCalledWith(RECORD_HREF));
    expect(await requestBodiesSentTo(fetchSpy, RESCIND_ROUTE)).toEqual([
      { reason: "The license was suspended." },
    ]);
    expect(takeRescissionNotice()).toEqual({
      practitionerId: PRACTITIONER_ID,
      privilegeStateCodes: ["OK"],
    });
  });

  it("asks for a reason, and sends nothing, when the reason is only spaces", async () => {
    const { fetchSpy } = await renderRescindPage();

    await userEvent.type(reasonField(), "   ");
    await userEvent.click(rescindButton());

    const summary = await screen.findByRole("alert");
    expect(
      within(summary).getByRole("link", { name: "Enter the reason" }),
    ).toHaveAttribute("href", "#rescissionReason");
    expect(await requestBodiesSentTo(fetchSpy, RESCIND_ROUTE)).toEqual([]);
    expect(router.push).not.toHaveBeenCalled();
  });

  it("says eligibility couldn't be rescinded, and keeps the reason to try again, when the API refuses", async () => {
    await renderRescindPage(
      ELIGIBLE_RECORD,
      errorResponse("INVALID_TRANSITION", 409),
    );

    await userEvent.type(reasonField(), "The license was suspended.");
    await userEvent.click(rescindButton());

    expect(
      await screen.findByText(
        /We couldn’t rescind Jordan Sample's eligibility/,
      ),
    ).toBeInTheDocument();
    expect(reasonField()).toHaveValue("The license was suspended.");
    expect(rescindButton()).toBeEnabled();
    expect(takeRescissionNotice()).toBeNull();
    expect(router.push).not.toHaveBeenCalled();
  });

  it.each([
    ["who may not rescind it", makePractitionerRecord()],
    [
      "when the PA has not applied",
      makePractitionerRecord({ application: null }),
    ],
  ])("shows no form, and a way back, to staff %s", async (_reader, record) => {
    await renderRescindPage(record);

    expect(
      screen.getByText(/You can’t rescind this PA’s eligibility/),
    ).toBeInTheDocument();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Back to the record" }),
    ).toHaveAttribute("href", RECORD_HREF);
  });

  it("says the record wasn't found when the state has no record of the PA", async () => {
    routeFetch({
      "GET /api/me": currentUserResponseForStaff("KS"),
      [RECORD_ROUTE]: errorResponse("NOT_FOUND", 404),
      "GET /api/public/states": successResponse(STATES),
    });
    renderSignedIn(<Page />);

    expect(
      await screen.findByText(/We couldn’t find this PA’s record/),
    ).toBeInTheDocument();
  });
});
