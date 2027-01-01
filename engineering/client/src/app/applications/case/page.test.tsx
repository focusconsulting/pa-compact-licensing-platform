import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { CurrentUserProvider } from "src/contexts/CurrentUserContext";
import type { ApplicationCase } from "src/lib/applicationReview";
import {
  APPLICATION_ID,
  errorResponse,
  STATES,
  successResponse,
} from "src/tests/application";
import {
  FSMB_LICENSE,
  LICENSE_ON_RECORD,
  makeApplicationCase,
  incompleteCase,
  makeLicenseNotOnRecord,
  PRACTITIONER_ID,
} from "src/tests/applicationReview";
import { expectNoAxeViolations } from "src/tests/axe";
import { routeFetch } from "src/tests/fetch";
import {
  enterDateInFields,
  getCellTextsByRow,
  getSectionByHeading,
  recordLinksFollowed,
} from "src/tests/page";
import {
  currentUserResponseForStaff,
  renderSignedIn,
  signInAsStaff,
} from "src/tests/staff";
import Page from "./page";

const APPLICATION_ROUTE = `GET /api/states/KS/applications/${APPLICATION_ID}`;
const LATER_APPLICATION_ID = "9b2f4c6e-1a3d-4e5f-8a7b-0c1d2e3f4a5b";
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
async function renderApplicationPage(
  application: ApplicationCase,
  additionalRoutes = {},
) {
  const fetchSpy = routeFetch({
    "GET /api/me": currentUserResponseForStaff("KS"),
    [APPLICATION_ROUTE]: successResponse(application),
    "GET /api/public/states": successResponse(STATES),
    ...additionalRoutes,
  });
  const view = renderSignedIn(<Page />);
  await screen.findByRole("heading", { level: 1, name: application.name });
  return { ...view, fetchSpy };
}

/** The text of every cell of the table named `name`, one list for each row. */
function getCellTextsByRowOfTable(name: string | RegExp) {
  return getCellTextsByRow(screen.getByRole("table", { name }));
}

/** The notice above the application's sections. The review form's upload field also announces its status, so the notice is found by where it is. */
const getNoticeAboveSections = () =>
  document.querySelector<HTMLElement>(".usa-alert--warning, .usa-alert--info")!;

describe("the application page", () => {
  it("shows the application's status, day received, and kind under the PA's name", async () => {
    const { container } = await renderApplicationPage(makeApplicationCase());

    expect(
      screen.getByText("Application for PA Compact eligibility").closest("p"),
    ).toHaveTextContent(
      "Under review Oct 14, 2026Application for PA Compact eligibility",
    );
    await expectNoAxeViolations(container);
  });

  it("links back to the list of applications to review in its breadcrumbs", async () => {
    await renderApplicationPage(makeApplicationCase());

    expect(
      screen.getByRole("link", { name: "Applications to review" }),
    ).toHaveAttribute("href", "/applications");
  });

  it("shows no notice when the state's record matches the license the PA gave", async () => {
    await renderApplicationPage(makeApplicationCase());

    expect(document.querySelector(".usa-alert")).toBeNull();
  });

  it("compares the license the PA gave with the state's record", async () => {
    await renderApplicationPage(makeApplicationCase());

    expect(getCellTextsByRowOfTable(/compared with Kansas' record/)).toEqual([
      ["Item", "The PA provided", "Kansas' record", "Same as Kansas' record"],
      ["State of Qualifying License number", "PA-000123", "PA-000123", "Yes"],
      ["License expiration date", "Jun 30, 2027", "Jun 30, 2027", "Yes"],
    ]);
  });

  it("says when the state's record of the license was made, that staff entered it, and to check it is this PA's", async () => {
    await renderApplicationPage(makeApplicationCase());

    const licenseDetails = getSectionByHeading("License details");
    expect(licenseDetails).toHaveTextContent(
      "Kansas' record as of Oct 12, 2026",
    );
    expect(licenseDetails).toHaveTextContent(
      "A license with this number is in Kansas' records. Check that it is this PA’s before you decide.Active, full and unrestricted. Issued Jul 1, 2021. Entered by Kansas' staff.",
    );
  });

  it("says the state's record of the license is restricted when it is", async () => {
    const restrictedRecord = { ...LICENSE_ON_RECORD, is_unrestricted: false };
    await renderApplicationPage(
      makeApplicationCase({
        license: {
          ...makeApplicationCase().license,
          on_record: restrictedRecord,
        },
      }),
    );

    expect(getSectionByHeading("License details")).toHaveTextContent(
      "Active, restricted. Issued Jul 1, 2021. Entered by Kansas' staff.",
    );
  });

  it("leaves out the issue date when the state's record of the license has none", async () => {
    const recordWithNoIssueDate = { ...LICENSE_ON_RECORD, issued_on: null };
    await renderApplicationPage(
      makeApplicationCase({
        license: {
          ...makeApplicationCase().license,
          on_record: recordWithNoIssueDate,
        },
      }),
    );

    expect(getSectionByHeading("License details")).toHaveTextContent(
      "Active, full and unrestricted. Entered by Kansas' staff.",
    );
  });

  it("warns that the license is not in the state's records, with a link to ask the PA", async () => {
    await renderApplicationPage(
      makeApplicationCase({ license: makeLicenseNotOnRecord() }),
    );

    const warning = getNoticeAboveSections();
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
  });

  it("shows Not found for the state's record when the license is not in the state's records", async () => {
    await renderApplicationPage(
      makeApplicationCase({ license: makeLicenseNotOnRecord() }),
    );

    expect(getCellTextsByRowOfTable(/compared with Kansas' record/)).toEqual([
      ["Item", "The PA provided", "Kansas' record", "Same as Kansas' record"],
      ["State of Qualifying License number", "PA-000123", "Not found", "No"],
      ["License expiration date", "Jun 30, 2027", "Not found", "No"],
    ]);
  });

  describe("when the PA gave no license number or expiration date", () => {
    const applicationWithNoLicenseGiven = makeApplicationCase({
      license: makeLicenseNotOnRecord({
        claimed_number: null,
        claimed_expires_on: null,
      }),
    });

    it("tells the reviewer to ask the PA for the license number", async () => {
      await renderApplicationPage(applicationWithNoLicenseGiven);

      expect(getNoticeAboveSections()).toHaveTextContent(
        "Jordan Sample gave no license number. Ask them for it before you decide.",
      );
    });

    it("shows Not provided for what the PA gave", async () => {
      await renderApplicationPage(applicationWithNoLicenseGiven);

      expect(getCellTextsByRowOfTable(/compared with Kansas' record/)).toEqual([
        ["Item", "The PA provided", "Kansas' record", "Same as Kansas' record"],
        [
          "State of Qualifying License number",
          "Not provided",
          "Not found",
          "No",
        ],
        ["License expiration date", "Not provided", "Not found", "No"],
      ]);
    });
  });

  it("gives staff who may review the application a link to ask the PA for more information", async () => {
    await renderApplicationPage(
      makeApplicationCase({
        license: makeLicenseNotOnRecord(),
        may_review: true,
      }),
    );

    expect(
      within(getNoticeAboveSections()).getByRole("link", {
        name: /Ask Jordan Sample/,
      }),
    ).toBeInTheDocument();
  });

  it("gives no link to ask the PA to staff who may not review the application", async () => {
    await renderApplicationPage(
      makeApplicationCase({
        license: makeLicenseNotOnRecord(),
        may_review: false,
      }),
    );

    expect(
      screen.queryByRole("link", { name: /Ask Jordan Sample/ }),
    ).not.toBeInTheDocument();
  });

  describe("when the state's record of the license is linked to another PA", () => {
    const applicationWithLicenseOfAnotherPa = makeApplicationCase({
      license: {
        ...makeApplicationCase().license,
        number_matches: false,
        expiry_matches: false,
        on_record_belongs_to_another_pa: true,
      },
    });

    it("warns that the license is linked to another PA", async () => {
      await renderApplicationPage(applicationWithLicenseOfAnotherPa);

      expect(getNoticeAboveSections()).toHaveTextContent(
        "License linked to another PAPA-000123 is in Kansas' records as another PA’s license. If the number looks wrong, ask Jordan Sample for more information.Ask Jordan Sample for more information",
      );
    });

    it("says the number and date are not the same as the state's record, though they are equal", async () => {
      await renderApplicationPage(applicationWithLicenseOfAnotherPa);

      expect(getCellTextsByRowOfTable(/compared with Kansas' record/)).toEqual([
        ["Item", "The PA provided", "Kansas' record", "Same as Kansas' record"],
        ["State of Qualifying License number", "PA-000123", "PA-000123", "No"],
        ["License expiration date", "Jun 30, 2027", "Jun 30, 2027", "No"],
      ]);
    });

    it("does not ask the reviewer to check that the license is this PA's", async () => {
      await renderApplicationPage(applicationWithLicenseOfAnotherPa);

      expect(getSectionByHeading("License details")).not.toHaveTextContent(
        "Check that it is this PA’s",
      );
    });
  });

  describe.each([
    ["another expiration date", "2028-06-30", "Jun 30, 2028"],
    ["no expiration date", null, "Not found"],
  ])(
    "when the state's record of the license has %s",
    (_caseName, expiresOnRecord, expiresOnRecordShown) => {
      const applicationWithExpirationDateThatDiffers = makeApplicationCase({
        license: {
          ...makeApplicationCase().license,
          on_record: { ...LICENSE_ON_RECORD, expires_on: expiresOnRecord },
          expiry_matches: false,
        },
      });

      it("warns that the expiration date doesn't match", async () => {
        await renderApplicationPage(applicationWithExpirationDateThatDiffers);

        expect(getNoticeAboveSections()).toHaveTextContent(
          "License expiration date doesn’t matchIf you need more from the PA, ask for it through the dashboard or directly, if needed, instead of recording a decision.Ask Jordan Sample for more information",
        );
      });

      it("says the expiration date is not the same as the state's record", async () => {
        await renderApplicationPage(applicationWithExpirationDateThatDiffers);

        expect(
          getCellTextsByRowOfTable(/compared with Kansas' record/)[2],
        ).toEqual([
          "License expiration date",
          "Jun 30, 2027",
          expiresOnRecordShown,
          "No",
        ]);
      });
    },
  );

  it("says when the same state found the PA not eligible before, with a link to their record", async () => {
    await renderApplicationPage(
      makeApplicationCase({
        earlier_denial: {
          practitioner_id: PRACTITIONER_ID,
          opened_at: "2026-01-05T17:00:00Z",
          decided_at: "2026-01-09T17:00:00Z",
        },
      }),
    );

    expect(getNoticeAboveSections()).toHaveTextContent(
      "Jordan Sample first applied for PA Compact eligibility on Jan 5, 2026. On Jan 9, 2026, Kansas determined that Jordan Sample was not eligible.",
    );
    expect(
      screen.getByRole("link", { name: "View Jordan Sample's record" }),
    ).toHaveAttribute("href", `/practitioners/record?id=${PRACTITIONER_ID}`);
  });

  it("lists the seven eligibility requirements", async () => {
    await renderApplicationPage(makeApplicationCase());

    expect(
      within(getSectionByHeading("Eligibility"))
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toEqual([
      "Graduated from a PA program accredited by ARC-PA",
      "Holds a current NCCPA certification",
      "Never found guilty of a felony or misdemeanor by a court, including through a guilty, no contest plea, or other similar plea. The licensing board that obtains the criminal background check results shall not share the results with the PA Compact Commission or any other entity.",
      "Never had a controlled substance license, permit or registration suspended or revoked by a state or the DEA",
      "Has a Social Security number",
      "Holds a full and unrestricted PA license in Kansas",
      "No PA license ever revoked. No PA license or Compact Privilege limited or restricted by an adverse action, now or in the last 2 years.",
    ]);
  });

  it("lists what the PA entered about themselves", async () => {
    await renderApplicationPage(makeApplicationCase());

    expect(
      getCellTextsByRowOfTable("What the PA entered about themselves"),
    ).toEqual([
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

  it("shows the statements the PA swore to, with the name they signed and the day", async () => {
    await renderApplicationPage(makeApplicationCase());

    expect(
      getSectionByHeading("Attestations, attested to on Oct 14, 2026"),
    ).toHaveTextContent(
      "“I swear that the information in this application is true and accurate.”Signed by typing their full legal name: Jordan Alex Sample, Oct 14, 2026.",
    );
  });

  it("shows None for each detail the PA left out", async () => {
    const application = makeApplicationCase();
    await renderApplicationPage({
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
      getCellTextsByRowOfTable("What the PA entered about themselves"),
    ).toEqual([
      ["Item", "Details"],
      ["Full legal name", "Jordan Alex Sample"],
      ["Date of birth", "None"],
      ["Other names used", "Jordan Example"],
      ["Primary residence address", "None"],
      ["Email for compact messages", "None"],
      ["Telephone", "None"],
      ["PA program and year", "None"],
      ["Current NCCPA certification number", "None"],
      ["NCCPA certification status", "None"],
      ["NCCPA certification expiration date", "None"],
      ["National Provider Identifier (NPI)", "None"],
    ]);
  });

  it("shows no signature line when the PA has not sworn to the statements", async () => {
    await renderApplicationPage(
      makeApplicationCase({ sworn_at: null, sworn_name: null }),
    );

    expect(getSectionByHeading("Attestations")).not.toHaveTextContent(
      "Signed by",
    );
  });
});

// NCCPA certifies PAs. The API asks it about the certification number the PA gave.
describe("NCCPA's answer on the application page", () => {
  const certificationFound = {
    outcome: "found" as const,
    fetched_at: "2026-10-14T17:00:05Z",
    status: "Certified" as const,
    certified_on: "2015-09-01",
    expires_on: "2027-12-31",
    last_name_differs: false,
  };

  it("shows the certification's status and dates under its requirement", async () => {
    await renderApplicationPage(
      makeApplicationCase({ certification: certificationFound }),
    );

    expect(getSectionByHeading("Eligibility")).toHaveTextContent(
      "Holds a current NCCPA certificationNCCPA reports: Certified. Certified Sep 1, 2015, expires Dec 31, 2027. Checked Oct 14, 2026.",
    );
  });

  it("says nothing about the last name when NCCPA's matches the PA's", async () => {
    await renderApplicationPage(
      makeApplicationCase({
        certification: { ...certificationFound, last_name_differs: false },
      }),
    );

    expect(getSectionByHeading("Eligibility")).not.toHaveTextContent(
      "different last name",
    );
  });

  it("says NCCPA has a different last name for the certification number when it does", async () => {
    await renderApplicationPage(
      makeApplicationCase({
        certification: { ...certificationFound, last_name_differs: true },
      }),
    );

    expect(getSectionByHeading("Eligibility")).toHaveTextContent(
      "NCCPA has a different last name for this certification number.",
    );
  });

  it("shows no certification dates when NCCPA gave none", async () => {
    await renderApplicationPage(
      makeApplicationCase({
        certification: {
          ...certificationFound,
          status: "Not Certified",
          certified_on: null,
          expires_on: null,
        },
      }),
    );

    expect(getSectionByHeading("Eligibility")).toHaveTextContent(
      "NCCPA reports: Not Certified. Checked Oct 14, 2026.",
    );
  });

  it.each([
    ["no_match", "NCCPA has no PA with this certification number."],
    [
      "failed",
      "NCCPA couldn’t be reached. It is asked again when the PA resubmits.",
    ],
  ] as const)(
    "says why NCCPA gave no certification when the lookup ended as %s",
    async (outcome, line) => {
      await renderApplicationPage(
        makeApplicationCase({
          certification: {
            ...certificationFound,
            outcome,
            status: null,
            certified_on: null,
            expires_on: null,
          },
        }),
      );

      expect(getSectionByHeading("Eligibility")).toHaveTextContent(line);
    },
  );
});

// FSMB reports the state licenses a PA holds. The API asks it by the PA's name and date of birth.
describe("FSMB's licenses on the application page", () => {
  const fsmbReport = {
    outcome: "found" as const,
    fetched_at: "2026-10-14T17:00:05Z",
    as_of: "2026-10-01T12:00:00Z",
    licenses: [FSMB_LICENSE],
  };

  it("shows FSMB's licenses from the state when the state has no record", async () => {
    await renderApplicationPage(
      makeApplicationCase({
        license: makeLicenseNotOnRecord({ fsmb: fsmbReport }),
      }),
    );

    expect(getSectionByHeading("License details")).toHaveTextContent(
      "FSMB’s report as of Oct 1, 2026",
    );
    expect(
      getCellTextsByRowOfTable(/Licenses FSMB reports from Kansas/),
    ).toEqual([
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

  it("shows Not given for the number, date and status FSMB left out of a license", async () => {
    const fsmbLicenseWithNothingGiven = {
      ...FSMB_LICENSE,
      license_number: null,
      expires_on: null,
      status: null,
      number_matches: false,
      expiry_matches: false,
    };
    await renderApplicationPage(
      makeApplicationCase({
        license: makeLicenseNotOnRecord({
          fsmb: { ...fsmbReport, licenses: [fsmbLicenseWithNothingGiven] },
        }),
      }),
    );

    expect(
      getCellTextsByRowOfTable(/Licenses FSMB reports from Kansas/)[1],
    ).toEqual(["Not given", "Not given", "Not given", "No", "No"]);
  });

  it("says No under both matches for an FSMB license whose number and date differ from what the PA gave", async () => {
    const fsmbLicenseThatMatchesNothing = {
      ...FSMB_LICENSE,
      license_number: "PA-000999",
      expires_on: "2028-06-30",
      number_matches: false,
      expiry_matches: false,
    };
    await renderApplicationPage(
      makeApplicationCase({
        license: makeLicenseNotOnRecord({
          fsmb: { ...fsmbReport, licenses: [fsmbLicenseThatMatchesNothing] },
        }),
      }),
    );

    expect(
      getCellTextsByRowOfTable(/Licenses FSMB reports from Kansas/)[1],
    ).toEqual(["PA-000999", "Jun 30, 2028", "Active", "No", "No"]);
  });

  it("leaves out the day of FSMB's report when FSMB gave none", async () => {
    await renderApplicationPage(
      makeApplicationCase({
        license: makeLicenseNotOnRecord({
          fsmb: { ...fsmbReport, as_of: null },
        }),
      }),
    );

    expect(getSectionByHeading("License details")).not.toHaveTextContent(
      "FSMB’s report as of",
    );
  });

  it("shows FSMB's licenses when the state's record has another expiration date", async () => {
    await renderApplicationPage(
      makeApplicationCase({
        license: {
          ...makeApplicationCase().license,
          expiry_matches: false,
          fsmb: fsmbReport,
        },
      }),
    );

    expect(
      screen.getByRole("table", { name: /Licenses FSMB reports from Kansas/ }),
    ).toBeInTheDocument();
  });

  it("leaves FSMB's licenses out when the state's record matches what the PA gave", async () => {
    await renderApplicationPage(
      makeApplicationCase({
        license: { ...makeApplicationCase().license, fsmb: fsmbReport },
      }),
    );

    expect(
      screen.queryByRole("table", { name: /Licenses FSMB reports/ }),
    ).not.toBeInTheDocument();
    expect(getNoticeAboveSections()).not.toBeInTheDocument();
  });

  describe("when the state's record matches but FSMB lists another number for the PA", () => {
    const fsmbLicenseWithAnotherNumber = {
      ...FSMB_LICENSE,
      license_number: "PA-000999",
      number_matches: false,
    };
    const applicationWithAnotherNumberAtFsmb = makeApplicationCase({
      license: {
        ...makeApplicationCase().license,
        fsmb: { ...fsmbReport, licenses: [fsmbLicenseWithAnotherNumber] },
      },
    });

    it("warns that FSMB doesn't list this license for the PA", async () => {
      await renderApplicationPage(applicationWithAnotherNumberAtFsmb);

      expect(getNoticeAboveSections()).toHaveTextContent(
        "FSMB doesn’t list this license for the PAPA-000123 is in Kansas' records, but FSMB’s report on Jordan Sample lists no license from Kansas with that number. Check that the license is Jordan Sample’s before you decide.Ask Jordan Sample for more information",
      );
    });

    it("shows FSMB's licenses", async () => {
      await renderApplicationPage(applicationWithAnotherNumberAtFsmb);

      expect(
        screen.getByRole("table", {
          name: /Licenses FSMB reports from Kansas/,
        }),
      ).toBeInTheDocument();
    });
  });

  it("warns when the state's record matches but FSMB's report on the PA lists no license from the state", async () => {
    await renderApplicationPage(
      makeApplicationCase({
        license: {
          ...makeApplicationCase().license,
          fsmb: { ...fsmbReport, licenses: [] },
        },
      }),
    );

    expect(getNoticeAboveSections()).toHaveTextContent(
      "FSMB doesn’t list this license for the PA",
    );
    expect(getSectionByHeading("License details")).toHaveTextContent(
      "FSMB’s report lists no license from Kansas.",
    );
  });

  it("gives no warning about FSMB when the state's record matches and FSMB has no report on the PA", async () => {
    await renderApplicationPage(
      makeApplicationCase({
        license: {
          ...makeApplicationCase().license,
          fsmb: { ...fsmbReport, outcome: "no_report", licenses: [] },
        },
      }),
    );

    expect(getNoticeAboveSections()).not.toBeInTheDocument();
    expect(getSectionByHeading("License details")).not.toHaveTextContent(
      "FSMB",
    );
  });

  it("gives only the warning that the license is not in the state's records when FSMB doesn't list it either", async () => {
    await renderApplicationPage(
      makeApplicationCase({
        license: makeLicenseNotOnRecord({
          fsmb: { ...fsmbReport, licenses: [] },
        }),
      }),
    );

    expect(getNoticeAboveSections()).toHaveTextContent(
      "License not in Kansas' records",
    );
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
      await renderApplicationPage(
        makeApplicationCase({
          license: makeLicenseNotOnRecord({
            fsmb: { ...fsmbReport, outcome, licenses: [] },
          }),
        }),
      );

      expect(getSectionByHeading("License details")).toHaveTextContent(line);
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
  const answeredRequest = {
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
    await renderApplicationPage(
      makeApplicationCase({ information_requests: [answeredRequest] }),
    );

    expect(getSectionByHeading("Information requested")).toHaveTextContent(
      "You asked on Oct 19, 2026Please send your PA program transcript.Jordan Sample replied on Oct 21, 2026My transcript is attached.transcript.pdf (PDF, 180 KB)",
    );
  });

  it("says the PA has not replied to a request still waiting on them", async () => {
    await renderApplicationPage(
      makeApplicationCase({
        information_requests: [
          { ...answeredRequest, replied_at: null, reply: null, documents: [] },
        ],
        status: "info_requested",
      }),
    );

    expect(getSectionByHeading("Information requested")).toHaveTextContent(
      "Jordan Sample has not replied yet.",
    );
  });

  it.each([
    ["Morgan Sample", "Morgan Sample asked on Oct 19, 2026"],
    [null, "Kansas asked on Oct 19, 2026"],
  ])(
    "names who asked when it was not the reader (%s)",
    async (askedBy, askedLine) => {
      await renderApplicationPage(
        makeApplicationCase({
          information_requests: [
            { ...answeredRequest, asked_by: askedBy, asked_by_caller: false },
          ],
        }),
      );

      expect(getSectionByHeading("Information requested")).toHaveTextContent(
        askedLine,
      );
    },
  );

  it("says an application is incomplete and links to withdraw it once the PA has not answered in time", async () => {
    const { container } = await renderApplicationPage(incompleteCase());

    expect(
      screen.getByText("Application for PA Compact eligibility").closest("p"),
    ).toHaveTextContent(/^Incomplete Oct 14, 2026/);
    expect(getSectionByHeading("Information requested")).toHaveTextContent(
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
    await renderApplicationPage(incompleteCase({ may_withdraw: false }));

    expect(getSectionByHeading("Information requested")).toHaveTextContent(
      /The application is incomplete\.$/,
    );
    expect(
      screen.queryByRole("link", { name: "Withdraw application" }),
    ).not.toBeInTheDocument();
  });

  it("shows how to withdraw under the unanswered request only, not under an earlier one the PA answered", async () => {
    const [unanswered] = incompleteCase().information_requests;
    await renderApplicationPage(
      incompleteCase({ information_requests: [unanswered, answeredRequest] }),
    );

    const [latest, earlier] = within(
      getSectionByHeading("Information requested"),
    ).getAllByRole("listitem");
    expect(latest).toHaveTextContent("Withdraw it to close it.");
    expect(earlier).not.toHaveTextContent("The application is incomplete.");
  });

  it("says the PA hasn't replied, with nothing to do about it, once the application is withdrawn", async () => {
    await renderApplicationPage(
      incompleteCase({
        status: "withdrawn",
        is_incomplete: false,
        may_withdraw: false,
      }),
    );

    expect(getSectionByHeading("Information requested")).toHaveTextContent(
      /Jordan Sample hasn’t replied\.$/,
    );
  });

  it("saves a file the PA sent by following its link in the same tab", async () => {
    const linksFollowed = recordLinksFollowed();
    await renderApplicationPage(
      makeApplicationCase({ information_requests: [answeredRequest] }),
      {
        [DOWNLOAD_ROUTE]: successResponse({
          url: "https://files.example/transcript.pdf",
          expires_at: "2026-10-21T17:05:00Z",
        }),
      },
    );

    await userEvent.click(
      screen.getByRole("button", { name: /transcript.pdf/ }),
    );

    await waitFor(() =>
      // An empty target means the link opens in the same tab.
      expect(linksFollowed).toEqual([
        { href: "https://files.example/transcript.pdf", target: "" },
      ]),
    );
  });

  it("says a file couldn't be opened when the API refuses the download", async () => {
    await renderApplicationPage(
      makeApplicationCase({ information_requests: [answeredRequest] }),
      {
        [DOWNLOAD_ROUTE]: errorResponse("NOT_FOUND", 404),
      },
    );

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
  const applicationWithLicenseNotOnRecord = makeApplicationCase({
    license: makeLicenseNotOnRecord(),
  });

  it("offers the form to staff who may review an application whose license is not on record", async () => {
    await renderApplicationPage({
      ...applicationWithLicenseNotOnRecord,
      may_review: true,
    });

    expect(
      screen.getByRole("heading", {
        level: 2,
        name: "Enter the license from your records",
      }),
    ).toBeInTheDocument();
  });

  it("leaves the form out for staff who may not review the application", async () => {
    await renderApplicationPage({
      ...applicationWithLicenseNotOnRecord,
      may_review: false,
    });

    expect(
      screen.queryByRole("heading", {
        name: "Enter the license from your records",
      }),
    ).not.toBeInTheDocument();
  });

  it("leaves the form out when the PA gave no license number, since there is none to save a license under", async () => {
    await renderApplicationPage(
      makeApplicationCase({
        license: makeLicenseNotOnRecord({ claimed_number: null }),
      }),
    );

    expect(
      screen.queryByRole("heading", {
        name: "Enter the license from your records",
      }),
    ).not.toBeInTheDocument();
  });

  it("leaves the form out when the license is on record", async () => {
    await renderApplicationPage(makeApplicationCase());

    expect(
      screen.queryByRole("heading", {
        name: "Enter the license from your records",
      }),
    ).not.toBeInTheDocument();
  });

  /**
   * Shows the page for an application whose license is not on record, ticks the review form's
   * box, and saves a license effective July 1, 2021. The API then answers with the application
   * whose license is on record. Returns the box that was ticked.
   */
  async function tickReviewFormBoxThenSaveLicense() {
    const { container } = await renderApplicationPage(
      applicationWithLicenseNotOnRecord,
      {
        [APPLICATION_ROUTE]: [
          successResponse(applicationWithLicenseNotOnRecord),
          successResponse(makeApplicationCase()),
        ],
        "PUT /api/states/KS/qualifying-licenses": successResponse({
          created: true,
        }),
      },
    );
    const checkedRequirementsBox = screen.getByRole("checkbox", {
      name: /I checked the license details and the requirements/,
    });
    await userEvent.click(checkedRequirementsBox);
    await enterDateInFields(container, "licenseStatusEffectiveOn", [
      "07",
      "1",
      "2021",
    ]);
    await userEvent.click(screen.getByRole("button", { name: "Save license" }));
    return checkedRequirementsBox;
  }

  it("shows the state's new record in place of the form once the license is saved", async () => {
    await tickReviewFormBoxThenSaveLicense();

    expect(
      await screen.findByText("Kansas' record as of Oct 12, 2026"),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("heading", {
        name: "Enter the license from your records",
      }),
    ).not.toBeInTheDocument();
  });

  it("keeps the box ticked in the review form once the license is saved", async () => {
    const checkedRequirementsBox = await tickReviewFormBoxThenSaveLicense();

    await screen.findByText("Kansas' record as of Oct 12, 2026");
    expect(checkedRequirementsBox).toBeInTheDocument();
    expect(checkedRequirementsBox).toBeChecked();
  });
});

describe("loading the application page", () => {
  it("says the application couldn't be found when the API answers 404", async () => {
    routeFetch({
      "GET /api/me": currentUserResponseForStaff("KS"),
      [APPLICATION_ROUTE]: errorResponse("NOT_FOUND", 404),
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
    routeFetch({ "GET /api/me": currentUserResponseForStaff("KS") });
    renderSignedIn(<Page />);

    expect(
      await screen.findByText(/We couldn’t find this application/),
    ).toBeInTheDocument();
  });

  it("says the application couldn't be found to Commission staff, who have no state", async () => {
    routeFetch({ "GET /api/me": currentUserResponseForStaff(null) });
    renderSignedIn(<Page />);

    expect(
      await screen.findByText(/We couldn’t find this application/),
    ).toBeInTheDocument();
  });

  it("says the application couldn't be loaded when the API fails another way", async () => {
    routeFetch({
      "GET /api/me": currentUserResponseForStaff("KS"),
      [APPLICATION_ROUTE]: errorResponse("FORBIDDEN", 403),
      "GET /api/public/states": successResponse(STATES),
    });
    renderSignedIn(<Page />);

    expect(
      await screen.findByText("We couldn’t load this application. Try again."),
    ).toBeInTheDocument();
  });

  it("shows nothing while the signed-in user has not loaded", () => {
    routeFetch({ "GET /api/me": errorResponse("USER_NOT_FOUND", 404) });
    render(<Page />);

    expect(screen.queryByRole("heading")).not.toBeInTheDocument();
  });

  /**
   * Opens the page on one application and, before it has loaded, moves the address to a second
   * application, which loads as "Jordan Later". Returns the function that ends the first load.
   */
  async function openLaterApplicationBeforeTheEarlierOneLoads() {
    let endEarlierLoad: ((response: Response) => void) | undefined;
    vi.mocked(globalThis.fetch).mockImplementation(async (input) => {
      const path = new URL((input as Request).url).pathname;
      if (path === "/api/me") return currentUserResponseForStaff("KS");
      if (path === "/api/public/states") return successResponse(STATES);
      if (path.endsWith(LATER_APPLICATION_ID))
        return successResponse(makeApplicationCase({ name: "Jordan Later" }));
      return new Promise<Response>((resolve) => {
        endEarlierLoad = resolve;
      });
    });
    const { rerender } = renderSignedIn(<Page />);
    await waitFor(() => expect(endEarlierLoad).toBeDefined());
    searchParams.id = LATER_APPLICATION_ID;
    rerender(
      <CurrentUserProvider>
        <Page />
      </CurrentUserProvider>,
    );
    await screen.findByRole("heading", { level: 1, name: "Jordan Later" });
    return endEarlierLoad!;
  }

  /** Lets every callback already waiting on a settled promise run. */
  const letSettledPromisesRun = () =>
    new Promise((resolve) => {
      setTimeout(resolve);
    });

  const getMainHeadingTexts = () =>
    screen
      .getAllByRole("heading", { level: 1 })
      .map((heading) => heading.textContent);

  it("keeps showing the application in the address when an earlier application finishes loading after it", async () => {
    const endEarlierLoad = await openLaterApplicationBeforeTheEarlierOneLoads();

    endEarlierLoad(
      successResponse(makeApplicationCase({ name: "Erin Earlier" })),
    );
    await letSettledPromisesRun();

    expect(getMainHeadingTexts()).toEqual(["Jordan Later"]);
  });

  it("keeps showing the application in the address when an earlier application fails to load after it", async () => {
    const endEarlierLoad = await openLaterApplicationBeforeTheEarlierOneLoads();

    endEarlierLoad(errorResponse("FORBIDDEN", 403));
    await letSettledPromisesRun();

    expect(getMainHeadingTexts()).toEqual(["Jordan Later"]);
  });
});
