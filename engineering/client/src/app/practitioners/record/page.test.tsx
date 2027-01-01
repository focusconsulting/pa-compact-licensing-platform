import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { PractitionerRecord } from "src/lib/practitionerRecord";
import { leaveRescissionNotice } from "src/lib/rescissionNotice";
import { errorResponse, STATES, successResponse } from "src/tests/application";
import { PRACTITIONER_ID } from "src/tests/applicationReview";
import { expectNoAxeViolations } from "src/tests/axe";
import { routeFetch } from "src/tests/fetch";
import {
  getCellTextsByRow,
  getSectionByHeading,
  recordLinksFollowed,
} from "src/tests/page";
import {
  makePractitionerRecord,
  makeRecordApplication,
  rescindedRecord,
} from "src/tests/practitionerRecord";
import {
  currentUserResponseForStaff,
  renderSignedIn,
  signInAsStaff,
} from "src/tests/staff";
import Page from "./page";

const RECORD_ROUTE = `GET /api/states/KS/practitioners/${PRACTITIONER_ID}`;

vi.mock("src/lib/auth");
vi.mock("src/contexts/AuthContext");
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => ({ get: () => PRACTITIONER_ID }),
}));

beforeEach(() => {
  vi.clearAllMocks();
  window.sessionStorage.clear();
  signInAsStaff();
});

/** Shows the page to Kansas staff with `record` as the API's answer, and waits for the PA's name. */
async function renderRecordPage(
  record: PractitionerRecord,
  additionalRoutes = {},
) {
  routeFetch({
    "GET /api/me": currentUserResponseForStaff("KS"),
    [RECORD_ROUTE]: successResponse(record),
    "GET /api/public/states": successResponse(STATES),
    ...additionalRoutes,
  });
  const view = renderSignedIn(<Page />);
  await screen.findByRole("heading", { level: 1, name: record.name });
  return view;
}

/** The summary box at the top of the record. */
const getSummaryBox = () =>
  screen.getByRole("heading", {
    level: 2,
    name: /compact|Application|Waiting|Eligibility rescinded/,
  }).parentElement!.parentElement!;

/** The text of every cell of the table of what the PA entered about themselves, one list for each row. */
const getPersonalDetailsRows = () =>
  getCellTextsByRow(
    screen.getByRole("table", { name: "What the PA entered about themselves" }),
  );

/** The text of the Details cell in the row for `item` in the table of what the PA entered about themselves. */
function getPersonalDetailsOfItem(item: string) {
  const row = getPersonalDetailsRows().find(([rowItem]) => rowItem === item);
  return row?.[1];
}

describe("the PA record page", () => {
  it("summarises an eligible PA's decision: their state, license, who verified it, and the background check", async () => {
    const { container } = await renderRecordPage(makePractitionerRecord());

    expect(getSummaryBox()).toHaveTextContent(
      "Eligible to participate in the compactKansas is Jordan Sample's State of Qualifying License.License PA-000123, expires Jun 30, 2027.Verified by Taylor Sample on Oct 20, 2026.Background check completed Oct 19, 2026.",
    );
    await expectNoAxeViolations(container);
  });

  it("shows the PA records breadcrumb as text, not a link", async () => {
    await renderRecordPage(makePractitionerRecord());

    // No page lists PA records, so the breadcrumb has nowhere to lead.
    expect(screen.getByText("PA records")).not.toHaveAttribute("href");
  });

  it("says when the state checked the requirements of an eligible PA", async () => {
    await renderRecordPage(makePractitionerRecord());

    expect(getSectionByHeading("Eligibility")).toHaveTextContent(
      "Kansas checked every requirement on Oct 20, 2026.",
    );
  });

  it("lists what the PA entered about themselves", async () => {
    await renderRecordPage(makePractitionerRecord());

    expect(getPersonalDetailsRows()).toEqual([
      ["Item", "Details"],
      ["Full legal name", "Jordan Alex Sample"],
      ["Date of birth", "Mar 14, 1988"],
      ["Other names used", "None"],
      [
        "Primary residence address",
        "100 Sample Street, Sample City, KS, 66002",
      ],
      ["Email for compact messages", "jordan@sample-pa.example"],
      ["Telephone", "None"],
      ["PA program and year", "Sample University PA program, 2015"],
      ["Current NCCPA certification number", "1234567"],
      ["NCCPA certification status", "None"],
      ["NCCPA certification expiration date", "None"],
      ["National Provider Identifier (NPI)", "None"],
    ]);
  });

  it("shows the name the PA signed their statements with, and the day", async () => {
    await renderRecordPage(makePractitionerRecord());

    expect(getSectionByHeading(/^Attestations/)).toHaveTextContent(
      "Signed by typing their full legal name: Jordan Alex Sample, Oct 14, 2026.",
    );
  });

  it("says an eligible PA has no Compact Privileges yet", async () => {
    await renderRecordPage(makePractitionerRecord());

    expect(getSectionByHeading("Compact Privileges")).toHaveTextContent(
      "None yet.",
    );
  });

  it("lists what happened to the application, newest first, with who did each", async () => {
    await renderRecordPage(makePractitionerRecord());

    expect(
      getCellTextsByRow(screen.getByRole("table", { name: "History" })),
    ).toEqual([
      ["Date", "What happened", "By"],
      ["Oct 20, 2026", "Email sent to the PA", "PA Compact"],
      ["Oct 20, 2026", "Decision recorded: Eligible", "Taylor Sample"],
      ["Oct 20, 2026", "Background check review recorded", "Taylor Sample"],
      [
        "Oct 20, 2026",
        "The requirements and the license checked",
        "Taylor Sample",
      ],
      ["Oct 14, 2026", "Application submitted", "Jordan Sample"],
    ]);
  });

  it("shows under each verified detail who entered it and which state verified it", async () => {
    const record = makePractitionerRecord();
    await renderRecordPage({
      ...record,
      personal: {
        ...record.personal,
        phone: "7855550100",
        npi: "1234567893",
        verified: {
          identity: {
            state_code: "KS",
            verified_at: "2026-10-20T17:00:00Z",
            entered_by: "Jordan Sample",
            changed_at: {},
          },
          residence: {
            state_code: "OK",
            verified_at: "2026-09-01T17:00:00Z",
            entered_by: null,
            changed_at: {},
          },
        },
      },
    });

    expect(getPersonalDetailsRows()).toEqual([
      ["Item", "Details"],
      [
        "Full legal name",
        "Jordan Alex SampleEntered by Jordan Sample. Verified by Kansas on Oct 20, 2026.",
      ],
      [
        "Date of birth",
        "Mar 14, 1988Entered by Jordan Sample. Verified by Kansas on Oct 20, 2026.",
      ],
      [
        "Other names used",
        "NoneEntered by Jordan Sample. Verified by Kansas on Oct 20, 2026.",
      ],
      [
        "Primary residence address",
        "100 Sample Street, Sample City, KS, 66002Verified by Oklahoma on Sep 1, 2026.",
      ],
      ["Email for compact messages", "jordan@sample-pa.example"],
      ["Telephone", "(785) 555-0100"],
      ["PA program and year", "Sample University PA program, 2015"],
      ["Current NCCPA certification number", "1234567"],
      ["NCCPA certification status", "None"],
      ["NCCPA certification expiration date", "None"],
      ["National Provider Identifier (NPI)", "1234567893"],
    ]);
  });

  it("lists in the history each change the PA made to their address, phone and email", async () => {
    await renderRecordPage(
      makePractitionerRecord({
        history: [
          {
            happened_at: "2026-11-02T17:00:00Z",
            kind: "address_changed",
            done_by: "Jordan Sample",
          },
          {
            happened_at: "2026-11-02T17:00:00Z",
            kind: "phone_changed",
            done_by: "Jordan Sample",
          },
          {
            happened_at: "2026-11-02T17:00:00Z",
            kind: "email_changed",
            done_by: "Jordan Sample",
          },
        ],
      }),
    );

    expect(
      getCellTextsByRow(screen.getByRole("table", { name: "History" })),
    ).toEqual([
      ["Date", "What happened", "By"],
      ["Nov 2, 2026", "Address changed", "Jordan Sample"],
      ["Nov 2, 2026", "Telephone number changed", "Jordan Sample"],
      ["Nov 2, 2026", "Email changed", "Jordan Sample"],
    ]);
  });

  it("says under an address the PA changed after Kansas verified it when it changed", async () => {
    const record = makePractitionerRecord();
    await renderRecordPage({
      ...record,
      personal: {
        ...record.personal,
        verified: {
          residence: {
            state_code: "KS",
            verified_at: "2026-10-20T17:00:00Z",
            entered_by: "Jordan Sample",
            changed_at: { address: "2026-11-02T17:00:00Z" },
          },
        },
      },
    });

    expect(getPersonalDetailsOfItem("Primary residence address")).toBe(
      "100 Sample Street, Sample City, KS, 66002Entered by Jordan Sample. Changed on Nov 2, 2026, after Kansas verified it on Oct 20, 2026.",
    );
  });

  it("says a phone changed after Kansas verified the contact details only under the phone, not the email", async () => {
    const record = makePractitionerRecord();
    await renderRecordPage({
      ...record,
      personal: {
        ...record.personal,
        phone: "7855550199",
        verified: {
          contact: {
            state_code: "KS",
            verified_at: "2026-10-20T17:00:00Z",
            entered_by: "Jordan Sample",
            changed_at: { phone: "2026-11-02T17:00:00Z" },
          },
        },
      },
    });

    expect([
      getPersonalDetailsOfItem("Email for compact messages"),
      getPersonalDetailsOfItem("Telephone"),
    ]).toEqual([
      "jordan@sample-pa.example" +
        "Entered by Jordan Sample. Verified by Kansas on Oct 20, 2026.",
      "(785) 555-0199" +
        "Entered by Jordan Sample. Changed on Nov 2, 2026, after Kansas verified it on Oct 20, 2026.",
    ]);
  });

  describe("for an eligible PA whose record has no license, decision date, reviewer or background check date", () => {
    const recordWithNoDecisionDetails = makePractitionerRecord({
      application: makeRecordApplication({
        license_number: null,
        license_expires_on: null,
        decided_at: null,
        decided_by: null,
        background_check_completed_on: null,
      }),
    });

    it("leaves the lines for those details out of the summary", async () => {
      await renderRecordPage(recordWithNoDecisionDetails);

      expect(getSummaryBox()).toHaveTextContent(
        /^Eligible to participate in the compactKansas is Jordan Sample's State of Qualifying License\.$/,
      );
    });

    it("leaves out the section on the requirements", async () => {
      await renderRecordPage(recordWithNoDecisionDetails);

      expect(
        screen.queryByRole("heading", { level: 2, name: "Eligibility" }),
      ).not.toBeInTheDocument();
    });
  });

  describe("for a PA found not eligible", () => {
    const recordOfPaFoundNotEligible = makePractitionerRecord({
      state_of_qualifying_license: null,
      application: makeRecordApplication({
        status: "denied",
        license_number: null,
        license_expires_on: null,
        denial_reason: "Does not hold current NCCPA certification",
      }),
    });

    it("summarises who decided, the reason, and how to appeal", async () => {
      await renderRecordPage(recordOfPaFoundNotEligible);

      expect(getSummaryBox()).toHaveTextContent(
        "Not eligible to participate in the compactDecision recorded by Taylor Sample on Oct 20, 2026.Reason: Does not hold current NCCPA certification.Jordan Sample can appeal to Kansas under its law and rules.",
      );
    });

    it("says when the state reviewed the requirements", async () => {
      await renderRecordPage(recordOfPaFoundNotEligible);

      expect(getSectionByHeading("Eligibility")).toHaveTextContent(
        "Kansas reviewed these requirements on Oct 20, 2026.",
      );
    });

    it("says the PA has no Compact Privileges", async () => {
      await renderRecordPage(recordOfPaFoundNotEligible);

      expect(getSectionByHeading("Compact Privileges")).toHaveTextContent(
        "None.",
      );
    });
  });

  it("gives only the appeal line for a not-eligible decision whose record has no date or reason", async () => {
    await renderRecordPage(
      makePractitionerRecord({
        application: makeRecordApplication({
          status: "denied",
          decided_at: null,
          decided_by: null,
          denial_reason: null,
        }),
      }),
    );

    expect(getSummaryBox()).toHaveTextContent(
      /^Not eligible to participate in the compactJordan Sample can appeal to Kansas under its law and rules\.$/,
    );
  });

  it("names the deciding state in the summary of an eligible decision that comes without the name of who decided", async () => {
    await renderRecordPage(
      makePractitionerRecord({
        application: makeRecordApplication({ decided_by: null }),
      }),
    );

    expect(getSummaryBox()).toHaveTextContent(
      "Eligible to participate in the compactKansas is Jordan Sample's State of Qualifying License.License PA-000123, expires Jun 30, 2027.Verified by Kansas on Oct 20, 2026.Background check completed Oct 19, 2026.",
    );
  });

  it.each([
    [
      true,
      "Kansas withdrew Jordan Sample's application for PA Compact eligibility on Dec 14, 2026.Reason: incomplete. Jordan Sample didn’t send the requested materials within 60 days of Kansas receiving the application.",
    ],
    [
      false,
      "Jordan Sample withdrew their application for PA Compact eligibility on Dec 14, 2026.",
    ],
  ])(
    "says who withdrew an application and that no decision was recorded (by the state: %s)",
    async (withdrawnByState, whoWithdrewIt) => {
      await renderRecordPage(
        makePractitionerRecord({
          state_of_qualifying_license: null,
          application: makeRecordApplication({
            status: "withdrawn",
            decided_at: null,
            decided_by: null,
            withdrawn_at: "2026-12-14T17:00:00Z",
            withdrawn_by_state: withdrawnByState,
          }),
        }),
      );

      expect(getSummaryBox()).toHaveTextContent(
        `Application withdrawn${whoWithdrewIt}To apply again, Jordan Sample must submit a new application.`,
      );
      expect(getSectionByHeading("Eligibility")).toHaveTextContent(
        "No decision was recorded. The application was withdrawn first.",
      );
      expect(getSectionByHeading("Compact Privileges")).toHaveTextContent(
        "None.",
      );
    },
  );

  it.each([
    [
      "with the reason, to staff of the state that gave it",
      "No longer holds a full and unrestricted license in Kansas.",
      "Reason: No longer holds a full and unrestricted license in Kansas.",
    ],
    ["without a reason, to staff of another state", null, ""],
  ])(
    "summarises rescinded eligibility %s",
    async (_reader, reason, reasonLine) => {
      const { container } = await renderRecordPage(
        rescindedRecord({ eligibility_withdrawal_reason: reason }),
      );

      expect(getSummaryBox().textContent).toBe(
        `Eligibility rescindedKansas rescinded Jordan Sample's eligibility on Nov 2, 2026.${reasonLine}Jordan Sample can appeal to Kansas under its law and rules.`,
      );
      expect(getSectionByHeading("Eligibility")).toHaveTextContent(
        "Kansas reviewed these requirements on Oct 20, 2026.",
      );
      expect(getSectionByHeading("Compact Privileges")).toHaveTextContent(
        "None.",
      );
      expect(
        within(getSectionByHeading("History")).getByText(
          "Eligibility rescinded",
        ),
      ).toBeInTheDocument();
      await expectNoAxeViolations(container);
    },
  );

  it("links to rescind eligibility for staff who may", async () => {
    await renderRecordPage(
      makePractitionerRecord({
        application: makeRecordApplication({ may_withdraw_eligibility: true }),
      }),
    );

    expect(
      screen.getByRole("link", { name: "Rescind eligibility" }),
    ).toHaveAttribute(
      "href",
      `/practitioners/record/rescind?id=${PRACTITIONER_ID}`,
    );
  });

  it("shows no link to rescind eligibility to staff who may not", async () => {
    await renderRecordPage(makePractitionerRecord());

    expect(
      screen.queryByRole("link", { name: "Rescind eligibility" }),
    ).not.toBeInTheDocument();
  });

  it.each([
    [[], "Jordan Sample held no Compact Privileges, so no state was emailed."],
    [["OK"], "Jordan Sample's Compact Privilege in Oklahoma was terminated."],
    [
      ["OK", "TX"],
      "Jordan Sample's Compact Privileges in Oklahoma and Texas were terminated.",
    ],
  ])(
    "says a rescission was recorded and which privileges ended, when the user comes from recording one (%j)",
    async (privilegeStateCodes, whatEnded) => {
      leaveRescissionNotice({
        practitionerId: PRACTITIONER_ID,
        privilegeStateCodes,
      });

      await renderRecordPage(rescindedRecord());

      expect(screen.getByRole("status")).toHaveTextContent(
        `Rescission recordedThe PA Compact Commission emailed Jordan Sample. ${whatEnded}`,
      );
    },
  );

  it("shows no message about a rescission recorded on another PA's record", async () => {
    leaveRescissionNotice({
      practitionerId: "22222222-2222-4222-8222-222222222222",
      privilegeStateCodes: [],
    });

    await renderRecordPage(makePractitionerRecord());

    expect(screen.queryByText("Rescission recorded")).not.toBeInTheDocument();
  });

  it("names the deciding state in the summary of a not-eligible decision that comes without the name of who decided", async () => {
    await renderRecordPage(
      makePractitionerRecord({
        state_of_qualifying_license: null,
        application: makeRecordApplication({
          status: "denied",
          decided_by: null,
          license_number: null,
          license_expires_on: null,
          denial_reason: "Does not hold current NCCPA certification",
        }),
      }),
    );

    expect(getSummaryBox()).toHaveTextContent(
      "Not eligible to participate in the compactDecision recorded by Kansas on Oct 20, 2026.Reason: Does not hold current NCCPA certification.Jordan Sample can appeal to Kansas under its law and rules.",
    );
  });

  describe("for a PA whose application is not decided and has no history", () => {
    const recordWithUndecidedApplication = makePractitionerRecord({
      application: makeRecordApplication({
        status: "submitted",
        decided_at: null,
        decided_by: null,
      }),
      history: [],
    });

    it("says in the summary when and where the application was sent", async () => {
      await renderRecordPage(recordWithUndecidedApplication);

      expect(getSummaryBox()).toHaveTextContent(
        "Application under reviewApplied to Kansas on Oct 14, 2026.",
      );
    });

    it("leaves out the section on the requirements", async () => {
      await renderRecordPage(recordWithUndecidedApplication);

      expect(
        screen.queryByRole("heading", { level: 2, name: "Eligibility" }),
      ).not.toBeInTheDocument();
    });

    it("leaves out the history table", async () => {
      await renderRecordPage(recordWithUndecidedApplication);

      expect(
        screen.queryByRole("table", { name: "History" }),
      ).not.toBeInTheDocument();
    });
  });

  describe("for a PA whose record has no application", () => {
    const recordWithNoApplication = makePractitionerRecord({
      application: null,
      history: [],
    });

    it("says the PA has not applied", async () => {
      await renderRecordPage(recordWithNoApplication);

      expect(screen.getByRole("status")).toHaveTextContent(
        "Jordan Sample has not applied for PA Compact eligibility.",
      );
    });

    it("says the PA has no Compact Privileges", async () => {
      await renderRecordPage(recordWithNoApplication);

      expect(getSectionByHeading("Compact Privileges")).toHaveTextContent(
        "None.",
      );
    });

    it("leaves out the section on the PA's statements", async () => {
      await renderRecordPage(recordWithNoApplication);

      expect(
        screen.queryByRole("heading", { level: 2, name: /^Attestations/ }),
      ).not.toBeInTheDocument();
    });
  });
});

describe("the state's documents on the PA record page", () => {
  const licenseCheckDocument = {
    id: "9a1b2c3d-0000-4000-8000-000000000002",
    file_name: "license-check.pdf",
    content_type: "application/pdf",
    size_bytes: 1000,
    kind: "proof",
    scan_status: "clean" as const,
    created_at: "2026-10-20T16:00:00Z",
  };
  const recordWithDocument = makePractitionerRecord({
    application: makeRecordApplication({ documents: [licenseCheckDocument] }),
  });
  const DOWNLOAD_ROUTE = `GET /api/states/KS/documents/${licenseCheckDocument.id}/download`;

  it("saves a document the state attached to its decision by following its link in the same tab", async () => {
    const linksFollowed = recordLinksFollowed();
    await renderRecordPage(recordWithDocument, {
      [DOWNLOAD_ROUTE]: successResponse({
        url: "https://files.example/license-check.pdf",
        expires_at: "2026-10-21T17:05:00Z",
      }),
    });

    await userEvent.click(
      within(
        getSectionByHeading("Documents attached to the decision"),
      ).getByRole("button", {
        name: "license-check.pdf",
      }),
    );

    await waitFor(() =>
      // An empty target means the link opens in the same tab.
      expect(linksFollowed).toEqual([
        { href: "https://files.example/license-check.pdf", target: "" },
      ]),
    );
  });

  it("says a document couldn't be opened when the API refuses the download", async () => {
    await renderRecordPage(recordWithDocument, {
      [DOWNLOAD_ROUTE]: errorResponse("NOT_FOUND", 404),
    });

    await userEvent.click(
      screen.getByRole("button", { name: "license-check.pdf" }),
    );

    expect(
      await screen.findByText("We couldn’t open license-check.pdf. Try again."),
    ).toBeInTheDocument();
  });
});

describe("loading the PA record page", () => {
  it("says the record couldn't be found when the state has no record of the PA", async () => {
    routeFetch({
      "GET /api/me": currentUserResponseForStaff("KS"),
      [RECORD_ROUTE]: errorResponse("NOT_FOUND", 404),
      "GET /api/public/states": successResponse(STATES),
    });
    renderSignedIn(<Page />);

    expect(
      await screen.findByText(
        "We couldn’t find this PA’s record. Your state may have no record of them.",
      ),
    ).toBeInTheDocument();
  });

  it("says the record couldn't be loaded when the API fails another way", async () => {
    routeFetch({
      "GET /api/me": currentUserResponseForStaff("KS"),
      [RECORD_ROUTE]: errorResponse("FORBIDDEN", 403),
      "GET /api/public/states": successResponse(STATES),
    });
    renderSignedIn(<Page />);

    expect(
      await screen.findByText("We couldn’t load this record. Try again."),
    ).toBeInTheDocument();
  });

  it("shows nothing while the signed-in user has not loaded", () => {
    routeFetch({ "GET /api/me": errorResponse("USER_NOT_FOUND", 404) });
    render(<Page />);

    expect(screen.queryByRole("heading")).not.toBeInTheDocument();
  });
});
