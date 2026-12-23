import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { PractitionerRecord } from "src/lib/practitionerRecord";
import { leaveRescissionNotice } from "src/lib/rescissionNotice";
import { errorResponse, successResponse } from "src/tests/application";
import { STATES } from "src/tests/applicationData";
import { expectNoAxeViolations } from "src/tests/axe";
import { routeFetch } from "src/tests/fetch";
import {
  practitionerRecord,
  recordApplication,
  rescindedRecord,
} from "src/tests/practitionerRecord";
import { meResponse, renderSignedIn, signInAsStaff } from "src/tests/staff";
import Page from "./page";

const PRACTITIONER_ID = "5f2c8e1a-7b3d-4c9e-8a1f-2d6b4e9c0a37";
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
async function renderRecord(record: PractitionerRecord, more = {}) {
  routeFetch({
    "GET /api/me": meResponse("KS"),
    [RECORD_ROUTE]: successResponse(record),
    "GET /api/public/states": successResponse(STATES),
    ...more,
  });
  const view = renderSignedIn(<Page />);
  await screen.findByRole("heading", { level: 1, name: record.name });
  return view;
}

/** The text of the summary box at the top of the record. */
const summary = () =>
  screen.getByRole("heading", {
    level: 2,
    name: /compact|Application|Waiting|Eligibility rescinded/,
  }).parentElement!.parentElement!;

const section = (heading: string | RegExp) =>
  screen.getByRole("heading", { level: 2, name: heading }).closest("section")!;

describe("the PA record page", () => {
  it("summarises an eligible PA's decision: their state, license, who verified it, and the background check", async () => {
    const { container } = await renderRecord(practitionerRecord());

    expect(summary()).toHaveTextContent(
      "Eligible to participate in the compactKansas is Jordan Sample's State of Qualifying License.License PA-000123, expires Jun 30, 2027.Verified by Taylor Sample on Oct 20, 2026.Background check completed Oct 19, 2026.",
    );
    expect(screen.getByText("PA records")).not.toHaveAttribute("href");
    await expectNoAxeViolations(container);
  });

  it("shows the requirements the state checked, the PA's details, their statements, and no privileges yet", async () => {
    await renderRecord(practitionerRecord());

    expect(section("Eligibility")).toHaveTextContent(
      "Kansas checked every requirement on Oct 20, 2026.",
    );
    expect(
      screen.getByRole("table", {
        name: "What the PA entered about themselves",
      }),
    ).toBeInTheDocument();
    expect(section(/^Attestations/)).toHaveTextContent(
      "Signed by typing their full legal name: Jordan Alex Sample, Oct 14, 2026.",
    );
    expect(section("Compact Privileges")).toHaveTextContent("None yet.");
  });

  it("lists what happened to the application, newest first, with who did each", async () => {
    await renderRecord(practitionerRecord());

    const rows = within(screen.getByRole("table", { name: "History" }))
      .getAllByRole("row")
      .map((row) => Array.from(row.children).map((cell) => cell.textContent));
    expect(rows).toEqual([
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

  it("shows under each verified detail who entered it and which state verified it, and lists the PA's later changes", async () => {
    const record = practitionerRecord();
    await renderRecord({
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
      history: [
        {
          at: "2026-11-02T17:00:00Z",
          what: "address_changed",
          by: "Jordan Sample",
        },
        {
          at: "2026-11-02T17:00:00Z",
          what: "phone_changed",
          by: "Jordan Sample",
        },
        {
          at: "2026-11-02T17:00:00Z",
          what: "email_changed",
          by: "Jordan Sample",
        },
      ],
    });

    const rows = within(
      screen.getByRole("table", {
        name: "What the PA entered about themselves",
      }),
    )
      .getAllByRole("row")
      .map((row) => Array.from(row.children).map((cell) => cell.textContent));
    expect(rows).toEqual([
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
    expect(
      within(screen.getByRole("table", { name: "History" }))
        .getAllByRole("row")
        .slice(1)
        .map((row) => row.children[1].textContent),
    ).toEqual(["Address changed", "Telephone number changed", "Email changed"]);
  });

  it("says under an address the PA changed after Kansas verified it when it changed", async () => {
    const record = practitionerRecord();
    await renderRecord({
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

    const addressRow = within(
      screen.getByRole("table", {
        name: "What the PA entered about themselves",
      }),
    )
      .getByRole("rowheader", { name: "Primary residence address" })
      .closest("tr") as HTMLElement;
    expect(addressRow.children[1].textContent).toBe(
      "100 Sample Street, Sample City, KS, 66002Entered by Jordan Sample. Changed on Nov 2, 2026, after Kansas verified it on Oct 20, 2026.",
    );
  });

  it("says a phone changed after Kansas verified the contact details only under the phone, not the email", async () => {
    const record = practitionerRecord();
    await renderRecord({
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

    const table = within(
      screen.getByRole("table", {
        name: "What the PA entered about themselves",
      }),
    );
    const detailsOf = (item: string) =>
      (
        table
          .getByRole("rowheader", { name: item })
          .closest("tr") as HTMLElement
      ).children[1].textContent;
    expect([
      detailsOf("Email for compact messages"),
      detailsOf("Telephone"),
    ]).toEqual([
      "jordan@sample-pa.example" +
        "Entered by Jordan Sample. Verified by Kansas on Oct 20, 2026.",
      "(785) 555-0199" +
        "Entered by Jordan Sample. Changed on Nov 2, 2026, after Kansas verified it on Oct 20, 2026.",
    ]);
  });

  it("leaves out of an eligible PA's summary each line the record has nothing for", async () => {
    await renderRecord(
      practitionerRecord({
        application: recordApplication({
          license_number: null,
          license_expires_on: null,
          decided_at: null,
          decided_by: null,
          background_check_completed_on: null,
        }),
      }),
    );

    expect(summary()).toHaveTextContent(
      /^Eligible to participate in the compactKansas is Jordan Sample's State of Qualifying License\.$/,
    );
    expect(
      screen.queryByRole("heading", { level: 2, name: "Eligibility" }),
    ).not.toBeInTheDocument();
  });

  it("summarises a PA found not eligible: who decided, the reason, and how to appeal", async () => {
    await renderRecord(
      practitionerRecord({
        state_of_qualifying_license: null,
        application: recordApplication({
          status: "denied",
          license_number: null,
          license_expires_on: null,
          denial_reason: "Does not hold current NCCPA certification",
        }),
      }),
    );

    expect(summary()).toHaveTextContent(
      "Not eligible to participate in the compactDecision recorded by Taylor Sample on Oct 20, 2026.Reason: Does not hold current NCCPA certification.Jordan Sample can appeal to Kansas under its law and rules.",
    );
    expect(section("Eligibility")).toHaveTextContent(
      "Kansas reviewed these requirements on Oct 20, 2026.",
    );
    expect(section("Compact Privileges")).toHaveTextContent("None.");
  });

  it("gives only the appeal line for a not-eligible decision whose record has no date or reason", async () => {
    await renderRecord(
      practitionerRecord({
        application: recordApplication({
          status: "denied",
          decided_at: null,
          decided_by: null,
          denial_reason: null,
        }),
      }),
    );

    expect(summary()).toHaveTextContent(
      /^Not eligible to participate in the compactJordan Sample can appeal to Kansas under its law and rules\.$/,
    );
  });

  it("says when and where an undecided application was sent, with no requirements section", async () => {
    await renderRecord(
      practitionerRecord({
        application: recordApplication({
          status: "submitted",
          decided_at: null,
          decided_by: null,
        }),
        history: [],
      }),
    );

    expect(summary()).toHaveTextContent(
      "Application under reviewApplied to Kansas on Oct 14, 2026.",
    );
    expect(
      screen.queryByRole("heading", { level: 2, name: "Eligibility" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("table", { name: "History" }),
    ).not.toBeInTheDocument();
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
      await renderRecord(
        practitionerRecord({
          state_of_qualifying_license: null,
          application: recordApplication({
            status: "withdrawn",
            decided_at: null,
            decided_by: null,
            withdrawn_at: "2026-12-14T17:00:00Z",
            withdrawn_by_state: withdrawnByState,
          }),
        }),
      );

      expect(summary()).toHaveTextContent(
        `Application withdrawn${whoWithdrewIt}To apply again, Jordan Sample must submit a new application.`,
      );
      expect(section("Eligibility")).toHaveTextContent(
        "No decision was recorded. The application was withdrawn first.",
      );
      expect(section("Compact Privileges")).toHaveTextContent("None.");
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
      const { container } = await renderRecord(
        rescindedRecord({ eligibility_withdrawal_reason: reason }),
      );

      expect(summary().textContent).toBe(
        `Eligibility rescindedKansas rescinded Jordan Sample's eligibility on Nov 2, 2026.${reasonLine}Jordan Sample can appeal to Kansas under its law and rules.`,
      );
      expect(section("Eligibility")).toHaveTextContent(
        "Kansas reviewed these requirements on Oct 20, 2026.",
      );
      expect(section("Compact Privileges")).toHaveTextContent("None.");
      expect(
        within(section("History")).getByText("Eligibility rescinded"),
      ).toBeInTheDocument();
      await expectNoAxeViolations(container);
    },
  );

  it("links to rescind eligibility for staff who may", async () => {
    await renderRecord(
      practitionerRecord({
        application: recordApplication({ may_withdraw_eligibility: true }),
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
    await renderRecord(practitionerRecord());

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

      await renderRecord(rescindedRecord());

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

    await renderRecord(practitionerRecord());

    expect(screen.queryByText("Rescission recorded")).not.toBeInTheDocument();
  });

  it("says a PA has not applied when their record has no application", async () => {
    await renderRecord(practitionerRecord({ application: null, history: [] }));

    expect(screen.getByRole("status")).toHaveTextContent(
      "Jordan Sample has not applied for PA Compact eligibility.",
    );
    expect(section("Compact Privileges")).toHaveTextContent("None.");
    expect(
      screen.queryByRole("heading", { level: 2, name: /^Attestations/ }),
    ).not.toBeInTheDocument();
  });
});

describe("the state's documents on the PA record page", () => {
  const document = {
    id: "9a1b2c3d-0000-4000-8000-000000000002",
    file_name: "license-check.pdf",
    content_type: "application/pdf",
    size_bytes: 1000,
    kind: "proof",
    scan_status: "clean" as const,
    created_at: "2026-10-20T16:00:00Z",
  };
  const withDocument = practitionerRecord({
    application: recordApplication({ documents: [document] }),
  });
  const DOWNLOAD_ROUTE = `GET /api/states/KS/documents/${document.id}/download`;

  it("saves a document the state attached to its decision by following its link in the same tab", async () => {
    const followed: string[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(
      function recordLinkFollowed(this: HTMLAnchorElement) {
        followed.push(`${this.href} ${this.target}`);
      },
    );
    await renderRecord(withDocument, {
      [DOWNLOAD_ROUTE]: successResponse({
        url: "https://files.example/license-check.pdf",
        expires_at: "2026-10-21T17:05:00Z",
      }),
    });

    await userEvent.click(
      within(section("Documents attached to the decision")).getByRole(
        "button",
        {
          name: "license-check.pdf",
        },
      ),
    );

    await waitFor(() =>
      expect(followed).toEqual(["https://files.example/license-check.pdf "]),
    );
  });

  it("says a document couldn't be opened when the API refuses the download", async () => {
    await renderRecord(withDocument, {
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
      "GET /api/me": meResponse("KS"),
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
      "GET /api/me": meResponse("KS"),
      [RECORD_ROUTE]: errorResponse("FORBIDDEN", 403),
      "GET /api/public/states": successResponse(STATES),
    });
    renderSignedIn(<Page />);

    expect(
      await screen.findByText("We couldn’t load this record. Try again."),
    ).toBeInTheDocument();
  });

  it("shows nothing until someone is signed in", () => {
    routeFetch({ "GET /api/me": errorResponse("USER_NOT_FOUND", 404) });
    render(<Page />);

    expect(screen.queryByRole("heading")).not.toBeInTheDocument();
  });
});
