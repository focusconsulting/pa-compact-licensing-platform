import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useEffect } from "react";
import { useFormContext } from "react-hook-form";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ApplicationCase } from "src/lib/applicationReview";
import { readAndClearReviewNotice } from "src/lib/reviewNotice";
import {
  APPLICATION_ID,
  errorResponse,
  errorSummaryLinks,
  successResponse,
} from "src/tests/application";
import {
  makeApplicationCase,
  makeApplicationRow,
  PRACTITIONER_ID,
} from "src/tests/applicationReview";
import { expectNoAxeViolations } from "src/tests/axe";
import { requestBodiesSentTo, routeFetch } from "src/tests/fetch";
import {
  enterDateInFields,
  getErrorSummaryLinksWithTargets,
  giveEveryElementASize,
} from "src/tests/page";
import { answerCurrentSessionAsSignedIn } from "src/tests/signIn";
import ReviewForm from "./ReviewForm";

const DECISION_ROUTE = `POST /api/states/KS/applications/${APPLICATION_ID}/decision`;
const router = vi.hoisted(() => ({ push: vi.fn() }));
const UPLOADED_DOCUMENT = { id: "doc-1", fileName: "license-check.pdf" };
const filePickerMock = vi.hoisted(() => ({ timesStartedEmpty: 0 }));

vi.mock("src/lib/auth");
vi.mock("next/navigation", () => ({ useRouter: () => router }));
// The real picker uploads a file and waits for its malware scan. This one stores an uploaded
// document in the form at once, which is all the review form reads from it. It counts each time
// the form replaces it with an empty picker, which would end an upload still on its way.
vi.mock("src/components/FilePickerField", () => ({
  FilePickerField: ({ id, label }: { id: string; label: string }) => {
    const form = useFormContext();
    useEffect(() => {
      filePickerMock.timesStartedEmpty += 1;
    }, []);
    return (
      <button
        type="button"
        onClick={() => form.setValue(id, UPLOADED_DOCUMENT)}
      >
        {label}
      </button>
    );
  },
}));

beforeEach(() => {
  vi.clearAllMocks();
  filePickerMock.timesStartedEmpty = 0;
  window.sessionStorage.clear();
  // The form asks the reviewer to confirm in a dialog.
  giveEveryElementASize();
  answerCurrentSessionAsSignedIn();
});

/** Shows the form for `application` in Kansas, with `decisionResponse` as the API's reply to a decision. */
function renderReviewForm(
  application: ApplicationCase = makeApplicationCase(),
  decisionResponse: Response = successResponse(
    makeApplicationRow({ status: "eligible" }),
  ),
) {
  const fetchSpy = routeFetch({ [DECISION_ROUTE]: decisionResponse });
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
  await enterDateInFields(container, "backgroundCheckDate", [month, day, year]);
}

const tickCheckedRequirementsBox = () =>
  userEvent.click(
    screen.getByRole("checkbox", {
      name: /I checked the license details and the requirements/,
    }),
  );
const chooseDecision = (decision: "Eligible" | "Not eligible") =>
  userEvent.click(screen.getByRole("radio", { name: decision }));
/** Presses the form's own "Record decision" button; the dialog has one with the same name. */
const pressRecordDecision = () =>
  userEvent.click(document.querySelector('form button[type="submit"]')!);
const confirmDecisionInDialog = () =>
  userEvent.click(
    within(screen.getByRole("dialog")).getByRole("button", {
      name: "Record decision",
    }),
  );

/** Fills in everything an eligible decision needs: the background check date, the box, and Eligible. */
async function fillInEligibleDecision(container: HTMLElement) {
  await enterBackgroundCheckDate(container);
  await tickCheckedRequirementsBox();
  await chooseDecision("Eligible");
}

describe("the review form", () => {
  it("lists every missing item, with a link to each, when nothing is filled in", async () => {
    const { container, fetchSpy } = renderReviewForm();

    await pressRecordDecision();

    expect(
      within(screen.getByRole("alert")).getByRole("heading"),
    ).toHaveTextContent("Complete these items to record your decision:");
    expect(getErrorSummaryLinksWithTargets()).toEqual([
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
    async (_caseName, date) => {
      const { container, fetchSpy } = renderReviewForm();
      await enterBackgroundCheckDate(container, date);
      await tickCheckedRequirementsBox();
      await chooseDecision("Eligible");

      await pressRecordDecision();

      expect(getErrorSummaryLinksWithTargets()).toEqual([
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
    const { container } = renderReviewForm();
    await enterBackgroundCheckDate(container);
    await tickCheckedRequirementsBox();
    await chooseDecision("Not eligible");

    await pressRecordDecision();

    expect(
      await errorSummaryLinks("Complete these items to record your decision:"),
    ).toEqual(["Choose a reason."]);
  });

  it("asks the reviewer to confirm an eligible decision before anything is sent", async () => {
    const { container, fetchSpy } = renderReviewForm();
    await fillInEligibleDecision(container);

    await pressRecordDecision();

    expect(screen.getByRole("dialog")).toHaveTextContent(
      "Jordan Sample is eligible to participate in the compact, and Kansas will serve as their state of qualifying license.",
    );
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("sends an eligible decision once the reviewer confirms it", async () => {
    const { container, fetchSpy } = renderReviewForm();
    await fillInEligibleDecision(container);

    await pressRecordDecision();
    await confirmDecisionInDialog();

    await waitFor(() => expect(router.push).toHaveBeenCalled());
    expect(await requestBodiesSentTo(fetchSpy, DECISION_ROUTE)).toEqual([
      {
        decision: "eligible",
        background_check_completed_on: "2026-10-20",
        checked_license_and_requirements: true,
        denial_reason_code: null,
        document_ids: [],
      },
    ]);
  });

  it("goes to the list of applications, and leaves it a notice, once an eligible decision is recorded", async () => {
    const application = makeApplicationCase({
      name: "Jordan Sample",
      practitioner_id: PRACTITIONER_ID,
    });
    const { container } = renderReviewForm(application);
    await fillInEligibleDecision(container);

    await pressRecordDecision();
    await confirmDecisionInDialog();

    await waitFor(() =>
      expect(router.push).toHaveBeenCalledWith("/applications"),
    );
    expect(readAndClearReviewNotice()).toEqual({
      kind: "eligible",
      name: "Jordan Sample",
      practitionerId: PRACTITIONER_ID,
      stateName: "Kansas",
    });
  });

  describe("a not-eligible decision with a reason chosen", () => {
    /** Fills in a not-eligible decision with the reason that the NCCPA certification is not current, and presses "Record decision". */
    async function fillInNotEligibleDecisionAndPressRecord(
      container: HTMLElement,
    ) {
      await enterBackgroundCheckDate(container);
      await tickCheckedRequirementsBox();
      await chooseDecision("Not eligible");
      await userEvent.selectOptions(
        screen.getByRole("combobox", { name: /Reason/ }),
        "nccpa_not_current",
      );
      await pressRecordDecision();
    }

    it("asks the reviewer to confirm it, saying the PA will be emailed and can appeal", async () => {
      const { container } = renderReviewForm();

      await fillInNotEligibleDecisionAndPressRecord(container);

      expect(screen.getByRole("dialog")).toHaveTextContent(
        "Jordan Sample is not eligible to participate in the compact. PA Compact Commission will email Jordan Sample the decision and that Jordan Sample can appeal to Kansas.",
      );
    });

    it("is sent with its reason once the reviewer confirms it", async () => {
      const { container, fetchSpy } = renderReviewForm();
      await fillInNotEligibleDecisionAndPressRecord(container);

      await confirmDecisionInDialog();

      await waitFor(() => expect(router.push).toHaveBeenCalled());
      expect(await requestBodiesSentTo(fetchSpy, DECISION_ROUTE)).toEqual([
        {
          decision: "not_eligible",
          background_check_completed_on: "2026-10-20",
          checked_license_and_requirements: true,
          denial_reason_code: "nccpa_not_current",
          document_ids: [],
        },
      ]);
    });

    it("leaves the list of applications a notice once it is recorded", async () => {
      const application = makeApplicationCase({
        name: "Jordan Sample",
        practitioner_id: PRACTITIONER_ID,
      });
      const { container } = renderReviewForm(application);
      await fillInNotEligibleDecisionAndPressRecord(container);

      await confirmDecisionInDialog();

      await waitFor(() => expect(router.push).toHaveBeenCalled());
      expect(readAndClearReviewNotice()).toEqual({
        kind: "notEligible",
        name: "Jordan Sample",
        practitionerId: PRACTITIONER_ID,
        stateName: "Kansas",
      });
    });
  });

  it("sends the documents the reviewer uploaded, and not one they removed", async () => {
    const { container, fetchSpy } = renderReviewForm();
    await fillInEligibleDecision(container);
    const uploadSupportingDocument = () =>
      userEvent.click(
        screen.getByRole("button", {
          name: "Documents that support your decision",
        }),
      );

    await uploadSupportingDocument();
    await userEvent.click(
      await screen.findByRole("button", { name: "Remove license-check.pdf" }),
    );
    expect(screen.queryByText("license-check.pdf")).not.toBeInTheDocument();
    await uploadSupportingDocument();
    await screen.findByRole("button", { name: "Remove license-check.pdf" });
    await pressRecordDecision();
    await confirmDecisionInDialog();

    await waitFor(() => expect(router.push).toHaveBeenCalled());
    expect(await requestBodiesSentTo(fetchSpy, DECISION_ROUTE)).toEqual([
      {
        decision: "eligible",
        background_check_completed_on: "2026-10-20",
        checked_license_and_requirements: true,
        denial_reason_code: null,
        document_ids: [UPLOADED_DOCUMENT.id],
      },
    ]);
  });

  it("keeps the same picker when a file is removed, so a file still uploading is not lost", async () => {
    renderReviewForm();
    await userEvent.click(
      screen.getByRole("button", {
        name: "Documents that support your decision",
      }),
    );
    await screen.findByRole("button", { name: "Remove license-check.pdf" });
    // Two: the picker the form starts with, and the empty one that replaces it once a file is
    // uploaded, ready for the next file.
    expect(filePickerMock.timesStartedEmpty).toBe(2);

    await userEvent.click(
      screen.getByRole("button", { name: "Remove license-check.pdf" }),
    );

    expect(screen.queryByText("license-check.pdf")).not.toBeInTheDocument();
    // Still two: removing the file did not replace the picker.
    expect(filePickerMock.timesStartedEmpty).toBe(2);
  });

  it("does not let the reviewer record the decision again while the first is being sent", async () => {
    const { container } = renderReviewForm();
    let resolveDecisionRequest: (response: Response) => void = () => {};
    vi.mocked(globalThis.fetch).mockReturnValue(
      new Promise<Response>((resolve) => {
        resolveDecisionRequest = resolve;
      }),
    );
    await fillInEligibleDecision(container);
    await pressRecordDecision();
    await confirmDecisionInDialog();

    const recordButton = document.querySelector('form button[type="submit"]');
    await waitFor(() => expect(recordButton).toBeDisabled());

    resolveDecisionRequest(errorResponse("INVALID_TRANSITION", 409));
    await screen.findByText(/no longer waiting on your state/);
    expect(recordButton).toBeEnabled();
  });

  it("does not let the reviewer choose Eligible, and says why, when there is no license to link", async () => {
    renderReviewForm(makeApplicationCase({ may_find_eligible: false }));

    expect(screen.getByRole("radio", { name: /^Eligible/ })).toBeDisabled();
    expect(
      screen.getByText(
        "Kansas has no record of this license, and neither does FSMB. Enter the license in your records first, or ask the PA for more information.",
      ),
    ).toBeInTheDocument();
  });

  it("links to the page for asking the PA for more information", () => {
    renderReviewForm();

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
      "LICENSE_NOT_ON_RECORD",
      errorResponse("LICENSE_NOT_ON_RECORD", 409),
      "Neither your state’s records nor FSMB has a license under the number the PA gave.",
    ],
    [
      "LINKED_TO_ANOTHER_PA",
      errorResponse("LINKED_TO_ANOTHER_PA", 409),
      "This license belongs to another PA in your state’s records.",
    ],
    [
      "INVALID_TRANSITION",
      errorResponse("INVALID_TRANSITION", 409),
      "This application is no longer waiting on your state.",
    ],
    [
      "DOCUMENT_NOT_CLEAN",
      errorResponse("DOCUMENT_NOT_CLEAN", 409, ["license-check.pdf"]),
      "One of your documents is still being checked for malware, or did not pass.",
    ],
    [
      "VALIDATION_ERROR for a background check date in the future",
      errorResponse("VALIDATION_ERROR", 422, [
        "body.background_check_completed_on: The date cannot be in the future",
      ]),
      "The date the background check was completed can’t be in the future.",
    ],
    [
      "VALIDATION_ERROR for another field",
      errorResponse("VALIDATION_ERROR", 422, ["body.decision: Field required"]),
      "Something went wrong. Try again.",
    ],
    [
      "VALIDATION_ERROR with no details",
      errorResponse("VALIDATION_ERROR", 422),
      "Something went wrong. Try again.",
    ],
    [
      "a 502 with no error code",
      Response.json({}, { status: 502 }),
      "Something went wrong. Try again.",
    ],
  ])(
    "says why the decision was not recorded, and stays on the page, when the API answers %s",
    async (_caseName, decisionResponse, message) => {
      const { container } = renderReviewForm(
        makeApplicationCase(),
        decisionResponse,
      );
      await fillInEligibleDecision(container);
      await pressRecordDecision();
      await confirmDecisionInDialog();

      const refusal = await screen.findByRole("alert");
      expect(refusal).toHaveTextContent("Your decision was not recorded");
      expect(refusal).toHaveTextContent(message);
      expect(router.push).not.toHaveBeenCalled();
      expect(readAndClearReviewNotice()).toBeNull();
    },
  );

  it("says something went wrong when the request never reaches the API", async () => {
    const { container } = renderReviewForm();
    vi.mocked(globalThis.fetch).mockRejectedValue(new TypeError("offline"));
    await fillInEligibleDecision(container);
    await pressRecordDecision();
    await confirmDecisionInDialog();

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Something went wrong. Try again.",
    );
  });
});
