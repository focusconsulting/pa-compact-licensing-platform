import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { CurrentUserContext } from "src/contexts/CurrentUserContext";
import type { PractitionerRecord } from "src/lib/practitionerRecord";
import { errorResponse, successResponse } from "src/tests/application";
import { STATES } from "src/tests/applicationData";
import { expectNoAxeViolations } from "src/tests/axe";
import { routeFetch } from "src/tests/fetch";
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

/** The ID of the PA in the page's address, which names the record to show. */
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
  signInAsStaff();
});

/**
 * Shows the page to Kansas staff with `record` as the API's answer, and waits for the PA's name.
 * `extraRoutes` gives the API's answer to any other call the test makes.
 */
async function renderRecordPage(
  record: PractitionerRecord,
  extraRoutes: Record<string, Response> = {},
) {
  routeFetch({
    "GET /api/me": currentUserResponseForStaff("KS"),
    [RECORD_ROUTE]: successResponse(record),
    "GET /api/public/states": successResponse(STATES),
    ...extraRoutes,
  });
  const view = renderSignedIn(<Page />);
  await screen.findByRole("heading", { level: 1, name: record.name });
  return view;
}

/** Returns the summary box at the top of the record: its heading and the lines under it. */
const getSummaryBox = () =>
  screen.getByRole("heading", {
    level: 2,
    name: /compact|Application|Waiting|Eligibility withdrawn/,
  }).parentElement!.parentElement!;

/** Returns the section of the record under the heading `heading`. */
const getSectionByHeading = (heading: string | RegExp) =>
  screen.getByRole("heading", { level: 2, name: heading }).closest("section")!;

describe("the PA record page", () => {
  it("summarises an eligible PA's decision: their state, license, who verified it, and the background check", async () => {
    const { container } = await renderRecordPage(makePractitionerRecord());

    expect(getSummaryBox()).toHaveTextContent(
      "Eligible to participate in the compactKansas is Jordan Sample's State of Qualifying License.License PA-000123, expires Jun 30, 2027.Verified by Taylor Sample on Oct 20, 2026.Background check completed Oct 19, 2026.",
    );
    await expectNoAxeViolations(container);
  });

  it("shows the PA records breadcrumb as text, not as a link", async () => {
    await renderRecordPage(makePractitionerRecord());

    expect(screen.getByText("PA records")).not.toHaveAttribute("href");
  });

  it("says when the state checked every requirement, for an eligible PA", async () => {
    await renderRecordPage(makePractitionerRecord());

    expect(getSectionByHeading("Eligibility")).toHaveTextContent(
      "Kansas checked every requirement on Oct 20, 2026.",
    );
  });

  it("shows the table of what the PA entered about themselves", async () => {
    await renderRecordPage(makePractitionerRecord());

    expect(
      screen.getByRole("table", {
        name: "What the PA entered about themselves",
      }),
    ).toBeInTheDocument();
  });

  it("shows the name the PA signed their attestations with, and the date they signed", async () => {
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

  it("leaves out of an eligible PA's summary each line the record has nothing for", async () => {
    await renderRecordPage(
      makePractitionerRecord({
        application: makeRecordApplication({
          license_number: null,
          license_expires_on: null,
          decided_at: null,
          decided_by: null,
          background_check_completed_on: null,
        }),
      }),
    );

    expect(getSummaryBox()).toHaveTextContent(
      /^Eligible to participate in the compactKansas is Jordan Sample's State of Qualifying License\.$/,
    );
  });

  it("shows no Eligibility section for an application with no decision date", async () => {
    await renderRecordPage(
      makePractitionerRecord({
        application: makeRecordApplication({ decided_at: null }),
      }),
    );

    expect(
      screen.queryByRole("heading", { level: 2, name: "Eligibility" }),
    ).not.toBeInTheDocument();
  });

  /** Jordan Sample's record after Kansas found them not eligible on Oct 20, 2026, with the reason it gave. */
  const recordFoundNotEligible = makePractitionerRecord({
    state_of_qualifying_license: null,
    application: makeRecordApplication({
      status: "denied",
      license_number: null,
      license_expires_on: null,
      denial_reason: "Does not hold current NCCPA certification",
    }),
  });

  it("summarises a PA found not eligible: who decided, the reason, and how to appeal", async () => {
    await renderRecordPage(recordFoundNotEligible);

    expect(getSummaryBox()).toHaveTextContent(
      "Not eligible to participate in the compactDecision recorded by Taylor Sample on Oct 20, 2026.Reason: Does not hold current NCCPA certification.Jordan Sample can appeal to Kansas under its law and rules.",
    );
  });

  it("says the state reviewed the requirements, not that it checked every one, for a PA found not eligible", async () => {
    await renderRecordPage(recordFoundNotEligible);

    expect(getSectionByHeading("Eligibility")).toHaveTextContent(
      "Kansas reviewed these requirements on Oct 20, 2026.",
    );
  });

  it("says a PA found not eligible has no Compact Privileges", async () => {
    await renderRecordPage(recordFoundNotEligible);

    expect(getSectionByHeading("Compact Privileges")).toHaveTextContent(
      /^Compact PrivilegesNone\.$/,
    );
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

  it("says when and where an undecided application was sent", async () => {
    await renderRecordPage(
      makePractitionerRecord({
        application: makeRecordApplication({
          status: "submitted",
          decided_at: null,
          decided_by: null,
        }),
      }),
    );

    expect(getSummaryBox()).toHaveTextContent(
      "Application under reviewApplied to Kansas on Oct 14, 2026.",
    );
  });

  it("shows no History table for a record with no history", async () => {
    await renderRecordPage(makePractitionerRecord({ history: [] }));

    expect(
      screen.queryByRole("table", { name: "History" }),
    ).not.toBeInTheDocument();
  });

  it("says a PA has not applied when their record has no application", async () => {
    await renderRecordPage(
      makePractitionerRecord({ application: null, history: [] }),
    );

    expect(screen.getByRole("status")).toHaveTextContent(
      "Jordan Sample has not applied for PA Compact eligibility.",
    );
  });

  it("says a PA who has not applied has no Compact Privileges, and shows no Attestations section", async () => {
    await renderRecordPage(
      makePractitionerRecord({ application: null, history: [] }),
    );

    expect(getSectionByHeading("Compact Privileges")).toHaveTextContent(
      /^Compact PrivilegesNone\.$/,
    );
    expect(
      screen.queryByRole("heading", { level: 2, name: /^Attestations/ }),
    ).not.toBeInTheDocument();
  });
});

describe("the state's documents on the PA record page", () => {
  const decisionDocument = {
    id: "9a1b2c3d-0000-4000-8000-000000000002",
    file_name: "license-check.pdf",
    content_type: "application/pdf",
    size_bytes: 1000,
    kind: "proof",
    scan_status: "clean" as const,
    created_at: "2026-10-20T16:00:00Z",
  };
  const recordWithDecisionDocument = makePractitionerRecord({
    application: makeRecordApplication({ documents: [decisionDocument] }),
  });
  const DOWNLOAD_ROUTE = `GET /api/states/KS/documents/${decisionDocument.id}/download`;

  it("saves a document the state attached to its decision by following its link in the same tab", async () => {
    // Each link the page follows, as its address, a space, and the tab it opens in. A link that
    // stays in the same tab names no tab, so its entry ends with the space.
    const followedLinks: string[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(
      function recordLinkFollowed(this: HTMLAnchorElement) {
        followedLinks.push(`${this.href} ${this.target}`);
      },
    );
    await renderRecordPage(recordWithDecisionDocument, {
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
      expect(followedLinks).toEqual([
        "https://files.example/license-check.pdf ",
      ]),
    );
  });

  it("says a document couldn't be opened when the API refuses the download", async () => {
    await renderRecordPage(recordWithDecisionDocument, {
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

  it("shows nothing, and asks the API for no record, while the signed-in user is not yet known", () => {
    const fetchSpy = routeFetch({});
    const { container } = render(
      <CurrentUserContext.Provider value={{ user: null, error: null }}>
        <Page />
      </CurrentUserContext.Provider>,
    );

    expect(container.textContent).toBe("");
    expect(fetchSpy).not.toHaveBeenCalled();
  });
});
