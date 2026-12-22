import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ApplicationCase } from "src/lib/applicationReview";
import { errorResponse, successResponse } from "src/tests/application";
import { STATES } from "src/tests/applicationData";
import {
  FSMB_LICENSE,
  LICENSE_ON_RECORD,
  applicationCase,
  incompleteCase,
  licenseNotOnRecord,
} from "src/tests/applicationReview";
import { expectNoAxeViolations } from "src/tests/axe";
import { routeFetch } from "src/tests/fetch";
import { meResponse, renderSignedIn, signInAsStaff } from "src/tests/staff";
import Page from "./page";

const APPLICATION_ID = "3d7e2a91-6b0c-4f58-a2e4-9c1b8f0d5e36";
const CASE_ROUTE = `GET /api/states/KS/applications/${APPLICATION_ID}`;
const searchParams = vi.hoisted(() => ({ id: null as string | null }));

vi.mock("src/lib/auth");
vi.mock("src/contexts/AuthContext");
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => ({ get: () => searchParams.id }),
}));

beforeEach(() => {
  vi.clearAllMocks();
  signInAsStaff();
  searchParams.id = APPLICATION_ID;
});

/** Shows the page to Kansas staff with `application` as the API's answer, and waits for its name. */
async function renderCase(application: ApplicationCase, more = {}) {
  const fetchSpy = routeFetch({
    "GET /api/me": meResponse("KS"),
    [CASE_ROUTE]: successResponse(application),
    "GET /api/public/states": successResponse(STATES),
    ...more,
  });
  const view = renderSignedIn(<Page />);
  await screen.findByRole("heading", { level: 1, name: application.name });
  return { ...view, fetchSpy };
}

/** The cell texts of each row of the table named `name`. */
function rowsOfTable(name: string | RegExp) {
  return within(screen.getByRole("table", { name }))
    .getAllByRole("row")
    .map((row) => Array.from(row.children).map((cell) => cell.textContent));
}

/** The notice above the application's sections. The review form's upload field also announces its status, so the notice is found by where it is. */
const notice = () =>
  document.querySelector<HTMLElement>(".usa-alert--warning, .usa-alert--info")!;

const section = (heading: string | RegExp) =>
  screen.getByRole("heading", { level: 2, name: heading }).closest("section")!;

describe("the application page", () => {
  it("shows the application's name, status, day received, and kind under breadcrumbs back to the list", async () => {
    const { container } = await renderCase(applicationCase());

    expect(
      screen.getByText("Application for PA Compact eligibility").closest("p"),
    ).toHaveTextContent(
      "Under review Oct 14, 2026Application for PA Compact eligibility",
    );
    expect(
      screen.getByRole("link", { name: "Applications to review" }),
    ).toHaveAttribute("href", "/applications");
    expect(document.querySelector(".usa-alert")).toBeNull();
    await expectNoAxeViolations(container);
  });

  it("compares the license the PA gave with the state's record, and says where the record came from", async () => {
    await renderCase(applicationCase());

    expect(rowsOfTable(/compared with Kansas' record/)).toEqual([
      ["Item", "The PA provided", "Kansas' record", "Same as Kansas' record"],
      ["State of Qualifying License number", "PA-000123", "PA-000123", "Yes"],
      ["License expiration date", "Jun 30, 2027", "Jun 30, 2027", "Yes"],
    ]);
    expect(section("License details")).toHaveTextContent(
      "Kansas' record as of Oct 12, 2026",
    );
    expect(section("License details")).toHaveTextContent(
      "A license with this number is in Kansas' records. Check that it is this PA’s before you decide.",
    );
    expect(section("License details")).toHaveTextContent(
      "Active, full and unrestricted. Issued Jul 1, 2021. Entered by Kansas' staff.",
    );
  });

  it("says a record is restricted, and leaves out the issue date the record lacks", async () => {
    const record = {
      ...LICENSE_ON_RECORD,
      is_unrestricted: false,
      issued_on: null,
    };
    await renderCase(
      applicationCase({
        license: { ...applicationCase().license, on_record: record },
      }),
    );

    expect(section("License details")).toHaveTextContent(
      "Active, restricted. Entered by Kansas' staff.",
    );
  });

  it("warns that the license is not in the state's records, with a link to ask the PA", async () => {
    await renderCase(applicationCase({ license: licenseNotOnRecord() }));

    const warning = notice();
    expect(warning).toHaveTextContent(
      "License not in Kansas' recordsPA-000123 isn’t in Kansas' records. If the number looks wrong, ask Jordan Sample for more information.",
    );
    expect(
      within(warning).getByRole("link", {
        name: "Ask Jordan Sample for more information",
      }),
    ).toHaveAttribute(
      "href",
      `/applications/case/request?id=${APPLICATION_ID}`,
    );
    expect(rowsOfTable(/compared with Kansas' record/).slice(1)).toEqual([
      ["State of Qualifying License number", "PA-000123", "Not found", "No"],
      ["License expiration date", "Jun 30, 2027", "Not found", "No"],
    ]);
  });

  it("says the PA gave no license number or date when they gave none", async () => {
    await renderCase(
      applicationCase({
        license: licenseNotOnRecord({
          claimed_number: null,
          claimed_expires_on: null,
        }),
      }),
    );

    expect(notice()).toHaveTextContent(
      "Jordan Sample gave no license number. Ask them for it before you decide.",
    );
    expect(rowsOfTable(/compared with Kansas' record/).slice(1)).toEqual([
      ["State of Qualifying License number", "Not provided", "Not found", "No"],
      ["License expiration date", "Not provided", "Not found", "No"],
    ]);
  });

  it("gives no link to ask the PA to staff who may not review the application", async () => {
    await renderCase(
      applicationCase({ license: licenseNotOnRecord(), may_review: false }),
    );

    expect(
      screen.queryByRole("link", { name: /Ask Jordan Sample/ }),
    ).not.toBeInTheDocument();
  });

  it("warns that the state's record of the license is linked to another PA, and counts it as no match", async () => {
    await renderCase(
      applicationCase({
        license: {
          ...applicationCase().license,
          number_matches: false,
          expiry_matches: false,
          on_record_belongs_to_another_pa: true,
        },
      }),
    );

    expect(notice()).toHaveTextContent(
      "License linked to another PAPA-000123 is in Kansas' records as another PA’s license. If the number looks wrong, ask Jordan Sample for more information.Ask Jordan Sample for more information",
    );
    expect(rowsOfTable(/compared with Kansas' record/).slice(1)).toEqual([
      ["State of Qualifying License number", "PA-000123", "PA-000123", "No"],
      ["License expiration date", "Jun 30, 2027", "Jun 30, 2027", "No"],
    ]);
    expect(section("License details")).not.toHaveTextContent(
      "Check that it is this PA’s",
    );
  });

  it("warns that the expiration date differs when the record has another date or none", async () => {
    const record = { ...LICENSE_ON_RECORD, expires_on: null };
    await renderCase(
      applicationCase({
        license: {
          ...applicationCase().license,
          on_record: record,
          expiry_matches: false,
        },
      }),
    );

    expect(notice()).toHaveTextContent(
      "License expiration date doesn’t matchIf you need more from the PA, ask for it through the dashboard or directly, if needed, instead of recording a decision.Ask Jordan Sample for more information",
    );
    expect(rowsOfTable(/compared with Kansas' record/)[2]).toEqual([
      "License expiration date",
      "Jun 30, 2027",
      "Not found",
      "No",
    ]);
  });

  it("says when the same state found the PA not eligible before, with a link to their record", async () => {
    await renderCase(
      applicationCase({
        earlier_denial: {
          practitioner_id: "5f2c8e1a-7b3d-4c9e-8a1f-2d6b4e9c0a37",
          opened_at: "2026-01-05T17:00:00Z",
          decided_at: "2026-01-09T17:00:00Z",
        },
      }),
    );

    expect(notice()).toHaveTextContent(
      "Jordan Sample first applied for PA Compact eligibility on Jan 5, 2026. On Jan 9, 2026, Kansas determined that Jordan Sample was not eligible.",
    );
    expect(
      screen.getByRole("link", { name: "View Jordan Sample's record" }),
    ).toHaveAttribute(
      "href",
      "/practitioners/record?id=5f2c8e1a-7b3d-4c9e-8a1f-2d6b4e9c0a37",
    );
  });

  it("lists the requirements, the PA's details, and the statements they swore to", async () => {
    await renderCase(applicationCase());

    expect(
      within(section("Eligibility"))
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toHaveLength(7);
    expect(section("Eligibility")).toHaveTextContent(
      "Holds a full and unrestricted PA license in Kansas",
    );
    expect(rowsOfTable("What the PA entered about themselves")).toEqual([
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
    expect(
      section("Attestations, attested to on Oct 14, 2026"),
    ).toHaveTextContent(
      "“I swear that the information in this application is true and accurate.”Signed by typing their full legal name: Jordan Alex Sample, Oct 14, 2026.",
    );
  });

  it("shows None for each detail the PA left out, and no signature line for an unsworn application", async () => {
    const application = applicationCase({ sworn_at: null, sworn_name: null });
    await renderCase({
      ...application,
      personal: {
        ...application.personal,
        date_of_birth: null,
        correspondence_email: null,
        residence_line1: null,
        residence_city: null,
        residence_region: null,
        residence_postal_code: null,
        other_names: ["Jordan Example"],
        nccpa_certification_number: null,
        pa_program_name: null,
        pa_program_graduation_year: null,
      },
    });

    expect(
      rowsOfTable("What the PA entered about themselves")
        .slice(2)
        .map(([, details]) => details),
    ).toEqual([
      "None",
      "Jordan Example",
      "None",
      "None",
      "None",
      "None",
      "None",
      "None",
      "None",
      "None",
    ]);
    expect(section("Attestations")).not.toHaveTextContent("Signed by");
  });
});

describe("NCCPA's answer on the application page", () => {
  const found = {
    outcome: "found" as const,
    fetched_at: "2026-10-14T17:00:05Z",
    status: "Certified" as const,
    certified_on: "2015-09-01",
    expires_on: "2027-12-31",
    last_name_differs: false,
  };

  it("shows the certification's status and dates under its requirement", async () => {
    await renderCase(applicationCase({ certification: found }));

    expect(section("Eligibility")).toHaveTextContent(
      "Holds a current NCCPA certificationNCCPA reports: Certified. Certified Sep 1, 2015, expires Dec 31, 2027. Checked Oct 14, 2026.",
    );
    expect(section("Eligibility")).not.toHaveTextContent("different last name");
  });

  it("flags a last name that differs, and shows no dates when NCCPA gave none", async () => {
    await renderCase(
      applicationCase({
        certification: {
          ...found,
          status: "Not Certified",
          certified_on: null,
          expires_on: null,
          last_name_differs: true,
        },
      }),
    );

    expect(section("Eligibility")).toHaveTextContent(
      "NCCPA reports: Not Certified. Checked Oct 14, 2026.NCCPA has a different last name for this certification number.",
    );
  });

  it.each([
    ["no_match", "NCCPA has no PA with this certification number."],
    [
      "failed",
      "NCCPA couldn’t be reached. It is asked again when the PA resubmits.",
    ],
  ] as const)("says so when the lookup ended as %s", async (outcome, line) => {
    await renderCase(
      applicationCase({
        certification: {
          ...found,
          outcome,
          status: null,
          certified_on: null,
          expires_on: null,
        },
      }),
    );

    expect(section("Eligibility")).toHaveTextContent(line);
  });
});

describe("FSMB's licenses on the application page", () => {
  const fsmb = {
    outcome: "found" as const,
    fetched_at: "2026-10-14T17:00:05Z",
    as_of: "2026-10-01T12:00:00Z",
    licenses: [FSMB_LICENSE],
  };

  it("shows FSMB's licenses from the state when the state has no record", async () => {
    await renderCase(
      applicationCase({ license: licenseNotOnRecord({ fsmb }) }),
    );

    expect(section("License details")).toHaveTextContent(
      "FSMB’s report as of Oct 1, 2026",
    );
    expect(rowsOfTable(/Licenses FSMB reports from Kansas/)).toEqual([
      [
        "License number",
        "Expiration date",
        "Status",
        "Number matches",
        "Date matches",
      ],
      ["PA-000123", "Jun 30, 2027", "Active", "Yes", "Yes"],
    ]);
  });

  it("shows what FSMB left out as not given, and a license that matches nothing", async () => {
    const unknown = {
      ...FSMB_LICENSE,
      license_number: null,
      expires_on: null,
      status: null,
      number_matches: false,
      expiry_matches: false,
    };
    await renderCase(
      applicationCase({
        license: licenseNotOnRecord({
          fsmb: { ...fsmb, as_of: null, licenses: [unknown] },
        }),
      }),
    );

    expect(rowsOfTable(/Licenses FSMB reports from Kansas/)[1]).toEqual([
      "Not given",
      "Not given",
      "Not given",
      "No",
      "No",
    ]);
    expect(section("License details")).not.toHaveTextContent(
      "FSMB’s report as of",
    );
  });

  it("shows FSMB's licenses when the state's record has another expiration date", async () => {
    await renderCase(
      applicationCase({
        license: { ...applicationCase().license, expiry_matches: false, fsmb },
      }),
    );

    expect(
      screen.getByRole("table", { name: /Licenses FSMB reports from Kansas/ }),
    ).toBeInTheDocument();
  });

  it("leaves FSMB's licenses out when the state's record matches what the PA gave", async () => {
    await renderCase(
      applicationCase({ license: { ...applicationCase().license, fsmb } }),
    );

    expect(
      screen.queryByRole("table", { name: /Licenses FSMB reports/ }),
    ).not.toBeInTheDocument();
    expect(notice()).not.toBeInTheDocument();
  });

  it("shows FSMB's licenses and warns when the state's record matches but FSMB lists another number for the PA", async () => {
    const another = {
      ...FSMB_LICENSE,
      license_number: "PA-000999",
      number_matches: false,
    };
    await renderCase(
      applicationCase({
        license: {
          ...applicationCase().license,
          fsmb: { ...fsmb, licenses: [another] },
        },
      }),
    );

    expect(notice()).toHaveTextContent(
      "FSMB doesn’t list this license for the PAPA-000123 is in Kansas' records, but FSMB’s report on Jordan Sample lists no license from Kansas with that number. Check that the license is Jordan Sample’s before you decide.Ask Jordan Sample for more information",
    );
    expect(
      screen.getByRole("table", { name: /Licenses FSMB reports from Kansas/ }),
    ).toBeInTheDocument();
  });

  it("warns when the state's record matches but FSMB's report on the PA lists no license from the state", async () => {
    await renderCase(
      applicationCase({
        license: {
          ...applicationCase().license,
          fsmb: { ...fsmb, licenses: [] },
        },
      }),
    );

    expect(notice()).toHaveTextContent(
      "FSMB doesn’t list this license for the PA",
    );
    expect(section("License details")).toHaveTextContent(
      "FSMB’s report lists no license from Kansas.",
    );
  });

  it("gives no warning about FSMB when the state's record matches and FSMB has no report on the PA", async () => {
    await renderCase(
      applicationCase({
        license: {
          ...applicationCase().license,
          fsmb: { ...fsmb, outcome: "no_report", licenses: [] },
        },
      }),
    );

    expect(notice()).not.toBeInTheDocument();
    expect(section("License details")).not.toHaveTextContent("FSMB");
  });

  it("gives only the warning that the license is not in the state's records when FSMB doesn't list it either", async () => {
    await renderCase(
      applicationCase({
        license: licenseNotOnRecord({ fsmb: { ...fsmb, licenses: [] } }),
      }),
    );

    expect(notice()).toHaveTextContent("License not in Kansas' records");
  });

  it.each([
    ["found", "FSMB’s report lists no license from Kansas."],
    ["no_match", "FSMB found no one with this PA’s name and date of birth."],
    [
      "several_matches",
      "FSMB found more than one person with this PA’s name and date of birth, so none was used.",
    ],
    ["no_report", "FSMB has no report on this PA."],
    [
      "failed",
      "FSMB couldn’t be reached. It is asked again when the PA resubmits.",
    ],
  ] as const)(
    "says why there is no FSMB license to show when the lookup ended as %s with none from the state",
    async (outcome, line) => {
      await renderCase(
        applicationCase({
          license: licenseNotOnRecord({
            fsmb: { ...fsmb, outcome, licenses: [] },
          }),
        }),
      );

      expect(section("License details")).toHaveTextContent(line);
    },
  );
});

describe("requests for information on the application page", () => {
  const transcript = {
    id: "9a1b2c3d-0000-4000-8000-000000000001",
    file_name: "transcript.pdf",
    content_type: "application/pdf",
    size_bytes: 184_000,
    kind: "proof",
    scan_status: "clean" as const,
    created_at: "2026-10-21T16:00:00Z",
  };
  const answered = {
    requested_at: "2026-10-19T17:00:00Z",
    asked_by: "Taylor Sample",
    asked_by_caller: true,
    note: "Please send your PA program transcript.",
    replied_at: "2026-10-21T17:00:00Z",
    reply: "My transcript is attached.",
    documents: [transcript],
  };
  const DOWNLOAD_ROUTE = `GET /api/states/KS/documents/${transcript.id}/download`;

  it("shows each request with the PA's reply and the file they sent", async () => {
    await renderCase(applicationCase({ information_requests: [answered] }));

    expect(section("Information requested")).toHaveTextContent(
      "You asked on Oct 19, 2026Please send your PA program transcript.Jordan Sample replied on Oct 21, 2026My transcript is attached.transcript.pdf (PDF, 180 KB)",
    );
  });

  it("says the PA has not replied to a request still waiting on them", async () => {
    await renderCase(
      applicationCase({
        information_requests: [
          { ...answered, replied_at: null, reply: null, documents: [] },
        ],
        status: "info_requested",
      }),
    );

    expect(section("Information requested")).toHaveTextContent(
      "Jordan Sample has not replied yet.",
    );
  });

  it.each([
    ["Morgan Sample", "Morgan Sample asked on Oct 19, 2026"],
    [null, "Kansas asked on Oct 19, 2026"],
  ])(
    "names who asked when it was not the reader (%s)",
    async (askedBy, askedLine) => {
      await renderCase(
        applicationCase({
          information_requests: [
            { ...answered, asked_by: askedBy, asked_by_caller: false },
          ],
        }),
      );

      expect(section("Information requested")).toHaveTextContent(askedLine);
    },
  );

  it("says an application is incomplete and links to withdraw it once the PA has not answered in time", async () => {
    const { container } = await renderCase(incompleteCase());

    expect(
      screen.getByText("Application for PA Compact eligibility").closest("p"),
    ).toHaveTextContent(/^Incomplete Oct 14, 2026/);
    expect(section("Information requested")).toHaveTextContent(
      "Jordan Sample hasn’t replied.Jordan Sample didn’t send the requested materials by Dec 13, 2026, 60 days after you received the application. The application is incomplete. Withdraw it to close it.",
    );
    expect(
      screen.getByRole("link", { name: "Withdraw application" }),
    ).toHaveAttribute(
      "href",
      `/applications/case/withdraw?id=${APPLICATION_ID}`,
    );
    expect(
      screen.queryByRole("button", { name: "Record decision" }),
    ).not.toBeInTheDocument();
    await expectNoAxeViolations(container);
  });

  it("says an application is incomplete, with no link to withdraw it, to staff who may not withdraw it", async () => {
    await renderCase(incompleteCase({ may_withdraw: false }));

    expect(section("Information requested")).toHaveTextContent(
      /The application is incomplete\.$/,
    );
    expect(
      screen.queryByRole("link", { name: "Withdraw application" }),
    ).not.toBeInTheDocument();
  });

  it("shows how to withdraw under the unanswered request only, not under an earlier one the PA answered", async () => {
    const [unanswered] = incompleteCase().information_requests;
    await renderCase(
      incompleteCase({ information_requests: [unanswered, answered] }),
    );

    const [latest, earlier] = within(
      section("Information requested"),
    ).getAllByRole("listitem");
    expect(latest).toHaveTextContent("Withdraw it to close it.");
    expect(earlier).not.toHaveTextContent("The application is incomplete.");
  });

  it("says the PA hasn't replied, with nothing to do about it, once the application is withdrawn", async () => {
    await renderCase(
      incompleteCase({
        status: "withdrawn",
        is_incomplete: false,
        may_withdraw: false,
      }),
    );

    expect(section("Information requested")).toHaveTextContent(
      /Jordan Sample hasn’t replied\.$/,
    );
  });

  it("saves a file the PA sent by following its link in the same tab", async () => {
    const followed: string[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(
      function recordLinkFollowed(this: HTMLAnchorElement) {
        followed.push(`${this.href} ${this.target}`);
      },
    );
    await renderCase(applicationCase({ information_requests: [answered] }), {
      [DOWNLOAD_ROUTE]: successResponse({
        url: "https://files.example/transcript.pdf",
        expires_at: "2026-10-21T17:05:00Z",
      }),
    });

    await userEvent.click(
      screen.getByRole("button", { name: /transcript.pdf/ }),
    );

    await waitFor(() =>
      expect(followed).toEqual(["https://files.example/transcript.pdf "]),
    );
  });

  it("says a file couldn't be opened when the API refuses the download", async () => {
    await renderCase(applicationCase({ information_requests: [answered] }), {
      [DOWNLOAD_ROUTE]: errorResponse("NOT_FOUND", 404),
    });

    await userEvent.click(
      screen.getByRole("button", { name: /transcript.pdf/ }),
    );

    expect(
      await screen.findByText(
        "We couldn’t open transcript.pdf (PDF, 180 KB). Try again.",
      ),
    ).toBeInTheDocument();
  });
});

describe("entering a license on the application page", () => {
  const withoutRecord = applicationCase({ license: licenseNotOnRecord() });

  it("offers the form to staff who may review an application whose license is not on record, and to nobody else", async () => {
    const first = await renderCase(withoutRecord);
    expect(
      screen.getByRole("heading", {
        level: 2,
        name: "Enter the license from your records",
      }),
    ).toBeInTheDocument();
    first.unmount();

    await renderCase({ ...withoutRecord, may_review: false });
    expect(
      screen.queryByRole("heading", {
        name: "Enter the license from your records",
      }),
    ).not.toBeInTheDocument();
  });

  it("leaves the form out when the PA gave no license number, since there is none to save a license under", async () => {
    await renderCase(
      applicationCase({
        license: licenseNotOnRecord({ claimed_number: null }),
      }),
    );

    expect(
      screen.queryByRole("heading", {
        name: "Enter the license from your records",
      }),
    ).not.toBeInTheDocument();
  });

  it("leaves the form out when the license is on record", async () => {
    await renderCase(applicationCase());

    expect(
      screen.queryByRole("heading", {
        name: "Enter the license from your records",
      }),
    ).not.toBeInTheDocument();
  });

  it("loads the application again once the license is saved, shows the state's new record, and keeps what was entered in the review form", async () => {
    const { container } = await renderCase(withoutRecord, {
      [CASE_ROUTE]: [
        successResponse(withoutRecord),
        successResponse(applicationCase()),
      ],
      "PUT /api/states/KS/qualifying-licenses": successResponse({
        created: true,
      }),
    });
    await userEvent.selectOptions(
      container.querySelector("#licenseStatusEffectiveOnMonth")!,
      "07",
    );
    await userEvent.type(
      container.querySelector("#licenseStatusEffectiveOnDay")!,
      "1",
    );
    await userEvent.type(
      container.querySelector("#licenseStatusEffectiveOnYear")!,
      "2021",
    );

    const checkedBox = screen.getByRole("checkbox", {
      name: /I checked the license details and the requirements/,
    });
    await userEvent.click(checkedBox);

    await userEvent.click(screen.getByRole("button", { name: "Save license" }));

    await waitFor(() =>
      expect(
        screen.queryByRole("heading", {
          name: "Enter the license from your records",
        }),
      ).not.toBeInTheDocument(),
    );
    expect(
      await screen.findByText("Kansas' record as of Oct 12, 2026"),
    ).toBeInTheDocument();
    expect(checkedBox).toBeInTheDocument();
    expect(checkedBox).toBeChecked();
  });
});

describe("loading the application page", () => {
  it("says the application couldn't be found when the API answers 404", async () => {
    routeFetch({
      "GET /api/me": meResponse("KS"),
      [CASE_ROUTE]: errorResponse("NOT_FOUND", 404),
      "GET /api/public/states": successResponse(STATES),
    });
    renderSignedIn(<Page />);

    expect(
      await screen.findByText(
        "We couldn’t find this application. It may belong to another state.",
      ),
    ).toBeInTheDocument();
  });

  it("says the application couldn't be found when the address names none", async () => {
    searchParams.id = null;
    routeFetch({ "GET /api/me": meResponse("KS") });
    renderSignedIn(<Page />);

    expect(
      await screen.findByText(/We couldn’t find this application/),
    ).toBeInTheDocument();
  });

  it("says the application couldn't be found to Commission staff, who have no state", async () => {
    routeFetch({ "GET /api/me": meResponse(null) });
    renderSignedIn(<Page />);

    expect(
      await screen.findByText(/We couldn’t find this application/),
    ).toBeInTheDocument();
  });

  it("says the application couldn't be loaded when the API fails another way", async () => {
    routeFetch({
      "GET /api/me": meResponse("KS"),
      [CASE_ROUTE]: errorResponse("FORBIDDEN", 403),
      "GET /api/public/states": successResponse(STATES),
    });
    renderSignedIn(<Page />);

    expect(
      await screen.findByText("We couldn’t load this application. Try again."),
    ).toBeInTheDocument();
  });

  it("shows nothing until someone is signed in", () => {
    routeFetch({ "GET /api/me": errorResponse("USER_NOT_FOUND", 404) });
    render(<Page />);

    expect(screen.queryByRole("heading")).not.toBeInTheDocument();
  });

  it("keeps nothing from a load that ends, or fails, after the page is left", async () => {
    const answers: ((response: Response) => void)[] = [];
    const answerLater = () =>
      new Promise<Response>((resolve) => {
        answers.push(resolve);
      });
    vi.mocked(globalThis.fetch).mockImplementation(async (input) => {
      const path = new URL((input as Request).url).pathname;
      if (path === "/api/me") return meResponse("KS");
      if (path === "/api/public/states") return successResponse(STATES);
      return answerLater();
    });
    const first = renderSignedIn(<Page />);
    await waitFor(() => expect(answers).toHaveLength(1));
    first.unmount();
    const second = renderSignedIn(<Page />);
    await waitFor(() => expect(answers).toHaveLength(2));
    second.unmount();

    answers[0](successResponse(applicationCase()));
    answers[1](errorResponse("FORBIDDEN", 403));
    await new Promise((resolve) => {
      setTimeout(resolve);
    });

    expect(screen.queryByRole("heading")).not.toBeInTheDocument();
  });
});
