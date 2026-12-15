import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { CognitoUserSession } from "amazon-cognito-identity-js";
import { useEffect } from "react";
import { useFormContext } from "react-hook-form";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ApplicationCase } from "src/lib/applicationReview";
import { getCurrentSession } from "src/lib/auth";
import { takeReviewNotice } from "src/lib/reviewNotice";
import { errorResponse, successResponse } from "src/tests/application";
import { applicationCase, applicationRow } from "src/tests/applicationReview";
import { expectNoAxeViolations } from "src/tests/axe";
import { requestBodiesSentTo, routeFetch } from "src/tests/fetch";
import ReviewForm from "./ReviewForm";

const APPLICATION_ID = "3d7e2a91-6b0c-4f58-a2e4-9c1b8f0d5e36";
const DECISION_ROUTE = `POST /api/states/KS/applications/${APPLICATION_ID}/decision`;
const router = vi.hoisted(() => ({ push: vi.fn() }));
const UPLOADED = { id: "doc-1", fileName: "license-check.pdf" };
const picker = vi.hoisted(() => ({ timesStartedEmpty: 0 }));

vi.mock("src/lib/auth");
vi.mock("next/navigation", () => ({ useRouter: () => router }));
// The real picker uploads a file and waits for its malware scan. This one stores an uploaded
// document in the form at once, which is all the review form reads from it. It counts each time
// the form replaces it with an empty picker, which would end an upload still on its way.
vi.mock("src/components/FilePickerField", () => ({
  FilePickerField: ({ id, label }: { id: string; label: string }) => {
    const form = useFormContext();
    useEffect(() => {
      picker.timesStartedEmpty += 1;
    }, []);
    return (
      <button type="button" onClick={() => form.setValue(id, UPLOADED)}>
        {label}
      </button>
    );
  },
}));

beforeEach(() => {
  vi.clearAllMocks();
  picker.timesStartedEmpty = 0;
  window.sessionStorage.clear();
  // The dialog keeps keyboard focus inside itself, and looks for something visible to focus.
  // The test browser draws nothing, so every element is given a size here.
  vi.spyOn(Element.prototype, "getClientRects").mockReturnValue([
    new DOMRect(0, 0, 1, 1),
  ] as unknown as DOMRectList);
  vi.mocked(getCurrentSession).mockResolvedValue({
    getIdToken: () => ({ getJwtToken: () => "valid-token" }),
  } as CognitoUserSession);
});

/** Shows the form for `application` in Kansas, with `answer` as the API's reply to a decision. */
function renderForm(
  application: ApplicationCase = applicationCase(),
  answer: Response = successResponse(applicationRow({ status: "eligible" })),
) {
  const fetchSpy = routeFetch({ [DECISION_ROUTE]: answer });
  const view = render(
    <ReviewForm application={application} stateCode="KS" stateName="Kansas" />,
  );
  return { ...view, fetchSpy };
}

/** Enters the day the background check was completed: October 20, 2026 unless another is given. */
async function enterBackgroundCheckDate(
  container: HTMLElement,
  { month = "10", day = "20", year = "2026" } = {},
) {
  await userEvent.selectOptions(
    container.querySelector("#backgroundCheckDateMonth")!,
    month,
  );
  await userEvent.type(
    container.querySelector("#backgroundCheckDateDay")!,
    day,
  );
  await userEvent.type(
    container.querySelector("#backgroundCheckDateYear")!,
    year,
  );
}

const tickChecked = () =>
  userEvent.click(
    screen.getByRole("checkbox", {
      name: /I checked the license details and the requirements/,
    }),
  );
const choose = (decision: "Eligible" | "Not eligible") =>
  userEvent.click(screen.getByRole("radio", { name: decision }));
/** Presses the form's own "Record decision" button; the dialog has one with the same name. */
const pressRecord = () =>
  userEvent.click(document.querySelector('form button[type="submit"]')!);
const confirmInDialog = () =>
  userEvent.click(
    within(screen.getByRole("dialog")).getByRole("button", {
      name: "Record decision",
    }),
  );

async function fillInEligible(container: HTMLElement) {
  await enterBackgroundCheckDate(container);
  await tickChecked();
  await choose("Eligible");
}

describe("the review form", () => {
  it("lists every missing item, with a link to each, when nothing is filled in", async () => {
    const { container, fetchSpy } = renderForm();

    await pressRecord();

    const summary = screen.getByRole("alert");
    expect(within(summary).getByRole("heading")).toHaveTextContent(
      "Complete these items to record your decision:",
    );
    expect(
      within(summary)
        .getAllByRole("link")
        .map((link) => [link.textContent, link.getAttribute("href")]),
    ).toEqual([
      [
        "Enter the date the background check was completed.",
        "#backgroundCheckDateMonth",
      ],
      [
        "Check the box to confirm you checked the license details and the requirements.",
        "#checkedRequirements",
      ],
      ["Choose Eligible or Not eligible.", "#decision-not_eligible"],
    ]);
    expect(
      screen.getByText(
        "Check the box to confirm you checked the license details and all of the requirements.",
      ),
    ).toBeInTheDocument();
    expect(fetchSpy).not.toHaveBeenCalled();
    await expectNoAxeViolations(container);
  });

  it.each([
    ["February 31", { month: "02", day: "31" }],
    ["a year of two digits", { year: "26" }],
  ])(
    "asks for a real date, and sends nothing, when the date is %s",
    async (_, date) => {
      const { container, fetchSpy } = renderForm();
      await enterBackgroundCheckDate(container, date);
      await tickChecked();
      await choose("Eligible");

      await pressRecord();

      const summary = screen.getByRole("alert");
      expect(
        within(summary)
          .getAllByRole("link")
          .map((link) => [link.textContent, link.getAttribute("href")]),
      ).toEqual([
        [
          "Enter a real date for the background check, with a four-digit year.",
          "#backgroundCheckDateMonth",
        ],
      ]);
      expect(
        screen.getByText("Enter a real date, with a four-digit year."),
      ).toBeInTheDocument();
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
      expect(fetchSpy).not.toHaveBeenCalled();
    },
  );

  it("asks for a reason when the decision is not eligible and none is chosen", async () => {
    const { container } = renderForm();
    await enterBackgroundCheckDate(container);
    await tickChecked();
    await choose("Not eligible");

    await pressRecord();

    expect(
      within(screen.getByRole("alert"))
        .getAllByRole("link")
        .map((link) => link.textContent),
    ).toEqual(["Choose a reason."]);
  });

  it("asks the reviewer to confirm an eligible decision, then records it and leaves a notice for the list", async () => {
    const { container, fetchSpy } = renderForm();
    await fillInEligible(container);

    await pressRecord();
    expect(screen.getByRole("dialog")).toHaveTextContent(
      "Jordan Sample is eligible to participate in the compact, and Kansas will serve as their state of qualifying license.",
    );
    await confirmInDialog();

    await waitFor(() =>
      expect(router.push).toHaveBeenCalledWith("/applications"),
    );
    expect(await requestBodiesSentTo(fetchSpy, DECISION_ROUTE)).toEqual([
      {
        decision: "eligible",
        background_check_completed_on: "2026-10-20",
        checked_license_and_requirements: true,
        denial_reason_code: null,
        document_ids: [],
      },
    ]);
    expect(takeReviewNotice()).toEqual({
      kind: "eligible",
      name: "Jordan Sample",
      practitionerId: "5f2c8e1a-7b3d-4c9e-8a1f-2d6b4e9c0a37",
      stateName: "Kansas",
    });
  });

  it("records a not-eligible decision with the reason chosen", async () => {
    const { container, fetchSpy } = renderForm();
    await enterBackgroundCheckDate(container);
    await tickChecked();
    await choose("Not eligible");
    await userEvent.selectOptions(
      screen.getByRole("combobox", { name: /Reason/ }),
      "nccpa_not_current",
    );

    await pressRecord();
    expect(screen.getByRole("dialog")).toHaveTextContent(
      "Jordan Sample is not eligible to participate in the compact. PA Compact Commission will email Jordan Sample the decision and that Jordan Sample can appeal to Kansas.",
    );
    await confirmInDialog();

    await waitFor(() => expect(router.push).toHaveBeenCalled());
    const [body] = await requestBodiesSentTo(fetchSpy, DECISION_ROUTE);
    expect([body.decision, body.denial_reason_code]).toEqual([
      "not_eligible",
      "nccpa_not_current",
    ]);
    expect(takeReviewNotice()?.kind).toBe("notEligible");
  });

  it("sends the documents the reviewer uploaded, and not one they removed", async () => {
    const { container, fetchSpy } = renderForm();
    await fillInEligible(container);
    const upload = () =>
      userEvent.click(
        screen.getByRole("button", {
          name: "Documents that support your decision",
        }),
      );

    await upload();
    await userEvent.click(
      await screen.findByRole("button", { name: "Remove license-check.pdf" }),
    );
    expect(screen.queryByText("license-check.pdf")).not.toBeInTheDocument();
    await upload();
    await screen.findByRole("button", { name: "Remove license-check.pdf" });
    await pressRecord();
    await confirmInDialog();

    await waitFor(() => expect(router.push).toHaveBeenCalled());
    const [body] = await requestBodiesSentTo(fetchSpy, DECISION_ROUTE);
    expect(body.document_ids).toEqual(["doc-1"]);
  });

  it("keeps the same picker when a file is removed, so a file still uploading is not lost", async () => {
    renderForm();
    await userEvent.click(
      screen.getByRole("button", {
        name: "Documents that support your decision",
      }),
    );
    await screen.findByRole("button", { name: "Remove license-check.pdf" });
    expect(picker.timesStartedEmpty).toBe(2);

    await userEvent.click(
      screen.getByRole("button", { name: "Remove license-check.pdf" }),
    );

    expect(screen.queryByText("license-check.pdf")).not.toBeInTheDocument();
    expect(picker.timesStartedEmpty).toBe(2);
  });

  it("does not let the reviewer record the decision again while the first is being sent", async () => {
    const { container } = renderForm();
    let answer: (response: Response) => void = () => {};
    vi.mocked(globalThis.fetch).mockReturnValue(
      new Promise<Response>((resolve) => {
        answer = resolve;
      }),
    );
    await fillInEligible(container);
    await pressRecord();
    await confirmInDialog();

    const recordButton = document.querySelector('form button[type="submit"]');
    await waitFor(() => expect(recordButton).toBeDisabled());

    answer(errorResponse("INVALID_TRANSITION", 409));
    await screen.findByText(/no longer waiting on your state/);
    expect(recordButton).toBeEnabled();
  });

  it("does not let the reviewer choose Eligible, and says why, when there is no license to link", async () => {
    renderForm(applicationCase({ may_find_eligible: false }));

    expect(screen.getByRole("radio", { name: /^Eligible/ })).toBeDisabled();
    expect(
      screen.getByText(
        "Kansas has no record of this license, and neither does FSMB. Enter the license in your records first, or ask the PA for more information.",
      ),
    ).toBeInTheDocument();
  });

  it("links to the page for asking the PA for more information", () => {
    renderForm();

    expect(
      screen.getByRole("link", {
        name: "Ask Jordan Sample for more information",
      }),
    ).toHaveAttribute(
      "href",
      `/applications/case/request?id=${APPLICATION_ID}`,
    );
  });
});

describe("a decision the API refuses", () => {
  it.each([
    [
      errorResponse("LICENSE_NOT_ON_RECORD", 409),
      "Neither your state’s records nor FSMB has a license under the number the PA gave.",
    ],
    [
      errorResponse("LINKED_TO_ANOTHER_PA", 409),
      "This license belongs to another PA in your state’s records.",
    ],
    [
      errorResponse("INVALID_TRANSITION", 409),
      "This application is no longer waiting on your state.",
    ],
    [
      errorResponse("DOCUMENT_NOT_CLEAN", 409, ["license-check.pdf"]),
      "One of your documents is still being checked for malware, or did not pass.",
    ],
    [
      errorResponse("VALIDATION_ERROR", 422, [
        "body.background_check_completed_on: The date cannot be in the future",
      ]),
      "The date the background check was completed can’t be in the future.",
    ],
    [
      errorResponse("VALIDATION_ERROR", 422, ["body.decision: Field required"]),
      "Something went wrong. Try again.",
    ],
    [
      errorResponse("VALIDATION_ERROR", 422),
      "Something went wrong. Try again.",
    ],
    [Response.json({}, { status: 502 }), "Something went wrong. Try again."],
  ])("says why, and stays on the page", async (answer, message) => {
    const { container } = renderForm(applicationCase(), answer);
    await fillInEligible(container);
    await pressRecord();
    await confirmInDialog();

    const refusal = await screen.findByRole("alert");
    expect(refusal).toHaveTextContent("Your decision was not recorded");
    expect(refusal).toHaveTextContent(message);
    expect(router.push).not.toHaveBeenCalled();
    expect(takeReviewNotice()).toBeNull();
  });

  it("says something went wrong when the request never reaches the API", async () => {
    const { container } = renderForm();
    vi.mocked(globalThis.fetch).mockRejectedValue(new TypeError("offline"));
    await fillInEligible(container);
    await pressRecord();
    await confirmInDialog();

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Something went wrong. Try again.",
    );
  });
});
