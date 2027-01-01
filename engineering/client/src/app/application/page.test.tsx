import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  APPLICATION_ID,
  STATES,
  errorResponse,
  errorSummaryLinks,
  makeApplication,
  makeProfile,
  successResponse,
  verifiedByKansas,
} from "src/tests/application";
import { expectNoAxeViolations } from "src/tests/axe";
import { requestBodiesSentTo, routeFetch } from "src/tests/fetch";
import {
  letAnsweredRequestsFinish,
  makePendingResponse,
} from "src/tests/pendingResponse";
import { signInWithEmail } from "src/tests/signIn";
import Page from "./page";

vi.mock("src/lib/auth");
vi.mock("src/contexts/AuthContext");
const push = vi.fn();
const replace = vi.fn();
// The same object each render, as Next.js gives, so the page loads once. A test that needs the
// page to load a second time replaces it.
let router = { push, replace };
vi.mock("next/navigation", () => ({ useRouter: () => router }));

const APPLICATION_PATH = `/api/me/applications/${APPLICATION_ID}`;

/** The qualifying license's State field. Both it and the address have a "State" label, so its hint tells them apart. */
const QUALIFYING_LICENSE_STATE = {
  name: "State *",
  description: /full and unrestricted PA license/,
};

beforeEach(() => {
  vi.clearAllMocks();
  signInWithEmail("pa@example.com");
});

/** Answers the page's requests for a PA with no application yet, unless `overrides` says otherwise. */
function routeApplicationPageRequests(
  overrides: Parameters<typeof routeFetch>[0] = {},
) {
  return routeFetch({
    "GET /api/me/applications": successResponse([]),
    "GET /api/me/profile": successResponse(makeProfile()),
    "GET /api/public/states": successResponse(STATES),
    "PATCH /api/me/profile": successResponse(makeProfile()),
    "POST /api/me/applications": successResponse(makeApplication(), 201),
    [`PATCH ${APPLICATION_PATH}`]: successResponse(makeApplication()),
    ...overrides,
  });
}

async function fillDateGroup(
  group: string,
  month: string,
  day: string,
  year: string,
) {
  const fields = within(screen.getByRole("group", { name: group }));
  await userEvent.selectOptions(fields.getByRole("combobox"), month);
  const [dayInput, yearInput] = fields.getAllByRole("textbox");
  await userEvent.type(dayInput, day);
  await userEvent.type(yearInput, year);
}

/** Chooses Oklahoma as the state. */
async function startApplicationAndFillEveryField() {
  await userEvent.click(
    await screen.findByRole("button", { name: "Start your application" }),
  );
  await userEvent.type(
    await screen.findByRole("textbox", { name: "Street address *" }),
    "100 Sample Street",
  );
  await userEvent.type(
    screen.getByRole("textbox", { name: "City *" }),
    "Sample City",
  );
  await userEvent.selectOptions(
    within(
      screen.getByRole("group", { name: "Primary residence address" }),
    ).getByRole("combobox", { name: "State *" }),
    "KS",
  );
  await userEvent.type(
    screen.getByRole("textbox", { name: "ZIP code *" }),
    "66601",
  );
  await userEvent.selectOptions(
    screen.getByRole("combobox", QUALIFYING_LICENSE_STATE),
    "OK",
  );
  await userEvent.type(
    screen.getByRole("textbox", { name: "License number *" }),
    "PA-000123",
  );
  await fillDateGroup("License expiration date", "12", "31", "2027");
  await fillDateGroup("Date of birth", "03", "14", "1988");
  await userEvent.type(
    screen.getByRole("textbox", { name: "NCCPA certification number *" }),
    "1234567",
  );
}

const COMPLETE_PROFILE = {
  date_of_birth: "1988-03-14",
  residence: {
    line1: "1 Main Street",
    line2: null,
    city: "Topeka",
    region: "KS",
    postal_code: "66601",
    country_code: "US",
  },
  nccpa_certification_number: "1234567",
};

const DRAFT_WITH_TWO_OTHER_NAMES = {
  "GET /api/me/applications": successResponse([
    makeApplication({
      claimed_license_number: "PA-9",
      claimed_license_expires_on: "2027-01-31",
    }),
  ]),
  "GET /api/me/profile": successResponse(
    makeProfile({
      ...COMPLETE_PROFILE,
      residence: { ...COMPLETE_PROFILE.residence, line2: "Apt 2" },
      other_names: [
        {
          first_name: "Jo",
          middle_name: null,
          last_name: "Smith",
          name_suffix: null,
        },
        {
          first_name: null,
          middle_name: null,
          last_name: "Jones",
          name_suffix: null,
        },
      ],
    }),
  ),
};

const KANSAS_ASKED_FOR_INFORMATION = {
  "GET /api/me/applications": successResponse([
    makeApplication({
      status: "info_requested",
      opened_at: "2026-10-14T15:00:00Z",
      request_note: "Upload your NCCPA certificate.",
      requested_at: "2026-10-19T15:00:00Z",
      resubmit_by: "2026-12-13",
      claimed_license_number: "PA-9",
      claimed_license_expires_on: "2027-01-31",
    }),
  ]),
  "GET /api/me/profile": successResponse(makeProfile(COMPLETE_PROFILE)),
};

const REPLY_UPLOAD = {
  id: "d1",
  kind: "information_response",
  file_name: "nccpa.pdf",
  content_type: "application/pdf",
  size_bytes: 10,
  created_at: "2026-10-20T15:00:00Z",
};

/** Answers as `KANSAS_ASKED_FOR_INFORMATION` does, for a PA whose reply upload, nccpa.pdf, has this scan status. */
function kansasAskedForInformationWithReplyUpload(
  scanStatus: "pending" | "clean" | "infected" | "error",
) {
  return {
    ...KANSAS_ASKED_FOR_INFORMATION,
    "GET /api/me/applications": successResponse([
      makeApplication({
        status: "info_requested",
        opened_at: "2026-10-14T15:00:00Z",
        request_note: "Upload your NCCPA certificate.",
        requested_at: "2026-10-19T15:00:00Z",
        resubmit_by: "2026-12-13",
        claimed_license_number: "PA-9",
        claimed_license_expires_on: "2027-01-31",
        response_document: { ...REPLY_UPLOAD, scan_status: scanStatus },
      }),
    ]),
  };
}

const REPLACEMENT_FILE_ID = "d2";
/** Answers the three requests of uploading certificate.pdf: creating the document, posting the file to storage, and reading the document, which the scan found clean. */
const UPLOAD_OF_A_REPLACEMENT_FILE_FOUND_CLEAN = {
  "POST /api/me/documents": successResponse(
    {
      document: {
        ...REPLY_UPLOAD,
        id: REPLACEMENT_FILE_ID,
        file_name: "certificate.pdf",
        scan_status: "pending",
      },
      upload: {
        url: "http://storage.test/documents",
        fields: { key: `documents/${REPLACEMENT_FILE_ID}` },
        expires_at: "2026-11-05T15:09:05Z",
      },
    },
    201,
  ),
  "POST /documents": new Response(null, { status: 204 }),
  [`GET /api/me/documents/${REPLACEMENT_FILE_ID}`]: successResponse({
    ...REPLY_UPLOAD,
    id: REPLACEMENT_FILE_ID,
    file_name: "certificate.pdf",
    scan_status: "clean",
  }),
};

/** Answers the page's requests for a PA with a Kansas draft that lacks only its license's expiration date. */
const DRAFT_WITHOUT_A_LICENSE_EXPIRATION_DATE = {
  "GET /api/me/applications": successResponse([
    makeApplication({ claimed_license_number: "PA-9" }),
  ]),
  "GET /api/me/profile": successResponse(makeProfile(COMPLETE_PROFILE)),
};

describe("the application's first step", () => {
  it("saves the PA's details, creates the application with its license, then goes to the statements step", async () => {
    const fetchSpy = routeApplicationPageRequests();
    const { container } = render(<Page />);
    await startApplicationAndFillEveryField();

    await userEvent.click(screen.getByRole("button", { name: "Continue" }));

    await waitFor(() =>
      expect(push).toHaveBeenCalledWith("/application/statements"),
    );
    expect(
      await requestBodiesSentTo(fetchSpy, "PATCH /api/me/profile"),
    ).toEqual([
      {
        date_of_birth: "1988-03-14",
        residence: {
          line1: "100 Sample Street",
          line2: null,
          city: "Sample City",
          region: "KS",
          postal_code: "66601",
          country_code: "US",
        },
        nccpa_certification_number: "1234567",
        other_names: [],
      },
    ]);
    expect(
      await requestBodiesSentTo(fetchSpy, "POST /api/me/applications"),
    ).toEqual([{ qualifying_license_state_code: "OK" }]);
    expect(
      await requestBodiesSentTo(fetchSpy, `PATCH ${APPLICATION_PATH}`),
    ).toEqual([
      {
        claimed_license_number: "PA-000123",
        claimed_license_expires_on: "2027-12-31",
        qualifying_license_state_code: "OK",
      },
    ]);
    await expectNoAxeViolations(container);
  });

  it("offers only live states in the state field", async () => {
    routeApplicationPageRequests();
    render(<Page />);
    await userEvent.click(
      await screen.findByRole("button", { name: "Start your application" }),
    );

    const select = await screen.findByRole(
      "combobox",
      QUALIFYING_LICENSE_STATE,
    );
    const offeredStateNames = within(select)
      .getAllByRole("option")
      .map((option) => option.textContent);
    expect(offeredStateNames).toEqual(["Kansas", "Oklahoma"]);
  });

  it("explains how joining works, with no form yet, to a PA with no application", async () => {
    routeApplicationPageRequests();
    const { container } = render(<Page />);

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "Join the PA Compact",
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Your NCCPA certification number"),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Continue" }),
    ).not.toBeInTheDocument();
    await expectNoAxeViolations(container);
  });

  it("shows a draft's saved answers, and saves it without creating another application", async () => {
    const fetchSpy = routeApplicationPageRequests(DRAFT_WITH_TWO_OTHER_NAMES);
    render(<Page />);

    expect(
      await screen.findByRole("textbox", { name: /^Street address line 2/ }),
    ).toHaveValue("Apt 2");
    await userEvent.click(screen.getByRole("button", { name: "Continue" }));

    await waitFor(() => expect(push).toHaveBeenCalled());
    expect(
      await requestBodiesSentTo(fetchSpy, "POST /api/me/applications"),
    ).toEqual([]);
    expect(
      await requestBodiesSentTo(fetchSpy, `PATCH ${APPLICATION_PATH}`),
    ).toEqual([
      {
        claimed_license_number: "PA-9",
        claimed_license_expires_on: "2027-01-31",
      },
    ]);
  });

  // The form shows only the first other name. Saving sends the whole list, so the second must be sent back unchanged.
  it("keeps a second other name, which the form does not show, when the first is changed", async () => {
    const fetchSpy = routeApplicationPageRequests(DRAFT_WITH_TWO_OTHER_NAMES);
    render(<Page />);

    await userEvent.type(
      await screen.findByRole("textbox", { name: /^Middle name/ }),
      "Lee",
    );
    await userEvent.click(screen.getByRole("button", { name: "Continue" }));

    await waitFor(() => expect(push).toHaveBeenCalled());
    const [saved] = await requestBodiesSentTo(
      fetchSpy,
      "PATCH /api/me/profile",
    );
    expect(saved.other_names).toEqual([
      {
        first_name: "Jo",
        middle_name: "Lee",
        last_name: "Smith",
        name_suffix: null,
      },
      {
        first_name: null,
        middle_name: null,
        last_name: "Jones",
        name_suffix: null,
      },
    ]);
  });

  it("shows the state's request and its deadline, and the state as text that cannot be changed", async () => {
    routeApplicationPageRequests(KANSAS_ASKED_FOR_INFORMATION);
    const { container } = render(<Page />);

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "Update your application",
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "Kansas needs more information" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Upload your NCCPA certificate."),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Asked on Oct 19, 2026. Resubmit by Dec 13, 2026."),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("combobox", QUALIFYING_LICENSE_STATE),
    ).not.toBeInTheDocument();
    expect(screen.getByText("Kansas", { selector: "p" })).toBeInTheDocument();
    expect(screen.queryByText(/withdraw/i)).not.toBeInTheDocument();
    expect(
      screen.getByText(
        "Only if Kansas' note asks for one. One file: PDF, Word, PNG or JPEG.",
      ),
    ).toBeInTheDocument();
    await expectNoAxeViolations(container);
  });

  it("saves the PA's reply with the license, and without the state, when answering a request", async () => {
    const fetchSpy = routeApplicationPageRequests(KANSAS_ASKED_FOR_INFORMATION);
    render(<Page />);

    await userEvent.type(
      await screen.findByRole("textbox", { name: /^Your reply to Kansas/ }),
      "Attached my certificate.",
    );
    await userEvent.click(screen.getByRole("button", { name: "Continue" }));

    await waitFor(() => expect(push).toHaveBeenCalled());
    expect(
      await requestBodiesSentTo(fetchSpy, `PATCH ${APPLICATION_PATH}`),
    ).toEqual([
      {
        claimed_license_number: "PA-9",
        claimed_license_expires_on: "2027-01-31",
        response_note: "Attached my certificate.",
      },
    ]);
  });

  it("shows the clean upload and the reply the PA already saved for the state's request", async () => {
    routeApplicationPageRequests({
      "GET /api/me/applications": successResponse([
        makeApplication({
          status: "info_requested",
          request_note: "Upload your NCCPA certificate.",
          requested_at: "2026-10-19T15:00:00Z",
          resubmit_by: "2026-12-13",
          qualifying_license_state_code: "OK",
          response_note: "Here it is.",
          response_document: { ...REPLY_UPLOAD, scan_status: "clean" },
        }),
      ]),
    });
    render(<Page />);

    expect(await screen.findByText("nccpa.pdf uploaded.")).toBeInTheDocument();
    expect(screen.getByText("Oklahoma", { selector: "p" })).toBeInTheDocument();
    expect(
      screen.getByRole("textbox", { name: /^Your reply to Oklahoma/ }),
    ).toHaveValue("Here it is.");
  });

  it.each(["infected", "error"] as const)(
    "does not show a reply upload as uploaded when its scan status is %s",
    async (scanStatus) => {
      routeApplicationPageRequests(
        kansasAskedForInformationWithReplyUpload(scanStatus),
      );
      render(<Page />);

      await screen.findByRole("button", { name: "Continue" });
      expect(screen.queryByText(/nccpa\.pdf/)).not.toBeInTheDocument();
    },
  );

  it("shows another file as uploaded when the PA chooses it in place of an infected upload, then continues", async () => {
    routeApplicationPageRequests({
      ...kansasAskedForInformationWithReplyUpload("infected"),
      ...UPLOAD_OF_A_REPLACEMENT_FILE_FOUND_CLEAN,
    });
    render(<Page />);
    await screen.findByRole("button", { name: "Continue" });

    await userEvent.upload(
      document.querySelector<HTMLInputElement>('input[type="file"]')!,
      new File(["%"], "certificate.pdf"),
    );

    expect(
      await screen.findByText("certificate.pdf uploaded."),
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Continue" }));
    await waitFor(() =>
      expect(push).toHaveBeenCalledWith("/application/statements"),
    );
  });

  it("shows a reply upload as uploaded once the scan that was running when the page loaded finds it clean", async () => {
    routeApplicationPageRequests({
      ...kansasAskedForInformationWithReplyUpload("pending"),
      [`GET /api/me/documents/${REPLY_UPLOAD.id}`]: successResponse({
        ...REPLY_UPLOAD,
        scan_status: "clean",
      }),
    });
    render(<Page />);

    expect(await screen.findByText("nccpa.pdf uploaded.")).toBeInTheDocument();
  });

  it("does not continue, and says to wait, while the reply upload is being scanned", async () => {
    const fetchSpy = routeApplicationPageRequests({
      ...kansasAskedForInformationWithReplyUpload("pending"),
      [`GET /api/me/documents/${REPLY_UPLOAD.id}`]: successResponse({
        ...REPLY_UPLOAD,
        scan_status: "pending",
      }),
    });
    render(<Page />);
    await screen.findByText("Checking nccpa.pdf for viruses…");

    await userEvent.click(screen.getByRole("button", { name: "Continue" }));

    expect(
      await errorSummaryLinks("Complete these items to continue:"),
    ).toEqual([
      "Wait until your file has been uploaded and checked for viruses, or choose another file.",
    ]);
    expect(push).not.toHaveBeenCalled();
    expect(
      await requestBodiesSentTo(fetchSpy, "PATCH /api/me/profile"),
    ).toEqual([]);
  });

  it("continues without the reply upload once the PA removes it while it is being scanned", async () => {
    const fetchSpy = routeApplicationPageRequests({
      ...kansasAskedForInformationWithReplyUpload("pending"),
      [`GET /api/me/documents/${REPLY_UPLOAD.id}`]: successResponse({
        ...REPLY_UPLOAD,
        scan_status: "pending",
      }),
      [`POST /api/me/documents/${REPLY_UPLOAD.id}/cancel-upload`]:
        successResponse({ ...REPLY_UPLOAD, scan_status: "error" }),
    });
    render(<Page />);
    await screen.findByText("Checking nccpa.pdf for viruses…");

    await userEvent.click(
      screen.getByRole("button", { name: "Remove nccpa.pdf" }),
    );
    await waitFor(() =>
      expect(screen.queryByText(/nccpa\.pdf/)).not.toBeInTheDocument(),
    );
    await userEvent.click(screen.getByRole("button", { name: "Continue" }));

    await waitFor(() =>
      expect(push).toHaveBeenCalledWith("/application/statements"),
    );
    expect(screen.queryByText(/nccpa\.pdf/)).not.toBeInTheDocument();
    expect(
      fetchSpy.mock.calls.filter(
        ([request]) =>
          (request as Request).method === "POST" &&
          (request as Request).url.endsWith("/cancel-upload"),
      ),
    ).toHaveLength(1);
  });

  it("redirects a PA whose application is submitted to the application received page", async () => {
    routeApplicationPageRequests({
      "GET /api/me/applications": successResponse([
        makeApplication({ status: "submitted" }),
      ]),
    });
    render(<Page />);

    await waitFor(() =>
      expect(replace).toHaveBeenCalledWith("/application/received"),
    );
  });

  it("redirects an eligible PA to their dashboard", async () => {
    routeApplicationPageRequests({
      "GET /api/me/applications": successResponse([
        makeApplication({ status: "eligible" }),
      ]),
    });
    render(<Page />);

    await waitFor(() => expect(replace).toHaveBeenCalledWith("/dashboard"));
    expect(
      screen.queryByRole("button", { name: "Continue" }),
    ).not.toBeInTheDocument();
  });

  it("shows what the state verified as text, and doesn't send it", async () => {
    const fetchSpy = routeApplicationPageRequests({
      "GET /api/me/applications": successResponse([
        makeApplication({
          claimed_license_number: "PA-9",
          claimed_license_expires_on: "2027-01-31",
        }),
      ]),
      "GET /api/me/profile": successResponse(
        makeProfile({
          date_of_birth: "1988-03-14",
          residence: {
            line1: "1 Main Street",
            line2: null,
            city: "Topeka",
            region: "KS",
            postal_code: "66601",
            country_code: "US",
          },
          nccpa_certification_number: "1234567",
          other_names: [
            {
              first_name: "Jo",
              middle_name: null,
              last_name: "Smith",
              name_suffix: null,
            },
          ],
          verified: verifiedByKansas(
            "date_of_birth",
            "other_names",
            "nccpa_certification_number",
          ),
        }),
      ),
    });
    render(<Page />);

    expect(await screen.findByText("Mar 14, 1988")).toBeInTheDocument();
    expect(screen.getByText("Jo Smith")).toBeInTheDocument();
    expect(screen.getByText("1234567")).toBeInTheDocument();
    expect(
      screen.getAllByText("Verified by Kansas on Oct 20, 2026"),
    ).toHaveLength(3);
    expect(
      screen.queryByRole("textbox", { name: /NCCPA/ }),
    ).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Continue" }));

    await waitFor(() => expect(push).toHaveBeenCalled());
    const [saved] = await requestBodiesSentTo(
      fetchSpy,
      "PATCH /api/me/profile",
    );
    expect(Object.keys(saved)).toEqual(["residence"]);
  });

  it("hides the other names inputs when the state verified that the PA has none", async () => {
    routeApplicationPageRequests({
      "GET /api/me/applications": successResponse([makeApplication()]),
      "GET /api/me/profile": successResponse(
        makeProfile({ verified: verifiedByKansas("other_names") }),
      ),
    });
    render(<Page />);

    await screen.findByRole("button", { name: "Continue" });
    expect(
      screen.queryByText("Other names you use or have used (optional)"),
    ).not.toBeInTheDocument();
  });

  it("shows the date of birth inputs when the date is marked verified but has no value", async () => {
    routeApplicationPageRequests({
      "GET /api/me/applications": successResponse([makeApplication()]),
      "GET /api/me/profile": successResponse(
        makeProfile({ verified: verifiedByKansas("date_of_birth") }),
      ),
    });
    render(<Page />);

    expect(
      await screen.findByRole("group", { name: "Date of birth" }),
    ).toBeInTheDocument();
  });

  it("saves the suffix entered for another name", async () => {
    const fetchSpy = routeApplicationPageRequests({
      "GET /api/me/applications": successResponse([
        makeApplication({
          claimed_license_number: "PA-9",
          claimed_license_expires_on: "2027-01-31",
        }),
      ]),
      "GET /api/me/profile": successResponse(
        makeProfile({
          date_of_birth: "1988-03-14",
          residence: {
            line1: "1 Main Street",
            line2: null,
            city: "Topeka",
            region: "KS",
            postal_code: "66601",
            country_code: "US",
          },
          nccpa_certification_number: "1234567",
        }),
      ),
    });
    render(<Page />);
    await userEvent.type(
      await screen.findByRole("textbox", { name: /^Last name/ }),
      "Smith",
    );
    await userEvent.type(
      screen.getByRole("textbox", { name: /^Suffix/ }),
      "Jr.",
    );

    await userEvent.click(screen.getByRole("button", { name: "Continue" }));

    await waitFor(() => expect(push).toHaveBeenCalled());
    const [saved] = await requestBodiesSentTo(
      fetchSpy,
      "PATCH /api/me/profile",
    );
    expect(saved.other_names).toEqual([
      {
        first_name: null,
        middle_name: null,
        last_name: "Smith",
        name_suffix: "Jr.",
      },
    ]);
  });

  it("lists the missing answers, and saves nothing, when the PA continues without them", async () => {
    const fetchSpy = routeApplicationPageRequests({
      "GET /api/me/applications": successResponse([makeApplication()]),
      "GET /api/me/profile": successResponse(
        makeProfile({
          residence: {
            line1: "1 Main Street",
            line2: null,
            city: "Topeka",
            region: "KS",
            postal_code: "66601",
            country_code: "US",
          },
          nccpa_certification_number: "1234567",
        }),
      ),
    });
    const { container } = render(<Page />);

    await userEvent.click(
      await screen.findByRole("button", { name: "Continue" }),
    );

    expect(
      await errorSummaryLinks("Complete these items to continue:"),
    ).toEqual([
      "Enter your license number.",
      "Enter your license expiration date.",
      "Enter your date of birth.",
    ]);
    expect(
      screen.getByRole("textbox", { name: "License number *" }),
    ).toHaveAccessibleDescription("Enter your license number.");
    await userEvent.click(
      screen.getByRole("link", { name: "Enter your date of birth." }),
    );
    expect(document.activeElement).toHaveAttribute("id", "dateOfBirthMonth");
    expect(
      await requestBodiesSentTo(fetchSpy, "PATCH /api/me/profile"),
    ).toEqual([]);
    await expectNoAxeViolations(container);
  });

  it("keeps a partly entered date, and links its inputs to the message, when the PA continues without the year", async () => {
    routeApplicationPageRequests(DRAFT_WITHOUT_A_LICENSE_EXPIRATION_DATE);
    render(<Page />);
    const dateInputs = () =>
      within(screen.getByRole("group", { name: "License expiration date" }));
    await screen.findByRole("button", { name: "Continue" });
    await userEvent.selectOptions(dateInputs().getByRole("combobox"), "12");
    await userEvent.type(dateInputs().getAllByRole("textbox")[0], "31");

    await userEvent.click(screen.getByRole("button", { name: "Continue" }));

    expect(
      await errorSummaryLinks("Complete these items to continue:"),
    ).toEqual(["Enter your license expiration date."]);
    expect(
      screen.getByRole("group", { name: "License expiration date" }),
    ).toHaveAccessibleDescription("Enter your license expiration date.");
    const [dayInput, yearInput] = dateInputs().getAllByRole("textbox");
    expect([
      dateInputs().getByRole<HTMLSelectElement>("combobox").value,
      (dayInput as HTMLInputElement).value,
      (yearInput as HTMLInputElement).value,
    ]).toEqual(["12", "31", ""]);
  });

  it("asks for a real license expiration date, and saves nothing, when its day is 99", async () => {
    const fetchSpy = routeApplicationPageRequests(
      DRAFT_WITHOUT_A_LICENSE_EXPIRATION_DATE,
    );
    render(<Page />);
    await screen.findByRole("button", { name: "Continue" });
    await fillDateGroup("License expiration date", "12", "99", "2027");

    await userEvent.click(screen.getByRole("button", { name: "Continue" }));

    expect(
      await errorSummaryLinks("Complete these items to continue:"),
    ).toEqual([
      "Enter a real license expiration date, with a four-digit year.",
    ]);
    expect(
      screen.getByRole("group", { name: "License expiration date" }),
    ).toHaveAccessibleDescription(
      "Enter a real license expiration date, with a four-digit year.",
    );
    expect(
      await requestBodiesSentTo(fetchSpy, "PATCH /api/me/profile"),
    ).toEqual([]);
  });

  it("asks for a real date of birth when it is February 31", async () => {
    routeApplicationPageRequests({
      "GET /api/me/applications": successResponse([
        makeApplication({
          claimed_license_number: "PA-9",
          claimed_license_expires_on: "2027-01-31",
        }),
      ]),
      "GET /api/me/profile": successResponse(
        makeProfile({ ...COMPLETE_PROFILE, date_of_birth: null }),
      ),
    });
    render(<Page />);
    await screen.findByRole("button", { name: "Continue" });
    await fillDateGroup("Date of birth", "02", "31", "1988");

    await userEvent.click(screen.getByRole("button", { name: "Continue" }));

    expect(
      await errorSummaryLinks("Complete these items to continue:"),
    ).toEqual(["Enter a real date of birth, with a four-digit year."]);
    expect(
      screen.getByRole("group", { name: "Date of birth" }),
    ).toHaveAccessibleDescription(
      "Enter a real date of birth, with a four-digit year.",
    );
  });

  it("asks for every required answer on a blank first step", async () => {
    routeApplicationPageRequests();
    render(<Page />);

    await userEvent.click(
      await screen.findByRole("button", { name: "Start your application" }),
    );
    await userEvent.click(screen.getByRole("button", { name: "Continue" }));

    expect(
      await errorSummaryLinks("Complete these items to continue:"),
    ).toEqual([
      "Enter your street address.",
      "Enter your city.",
      "Select your state.",
      "Enter your ZIP code.",
      "Select your state.",
      "Enter your license number.",
      "Enter your license expiration date.",
      "Enter your date of birth.",
      "Enter your NCCPA certification number.",
    ]);
  });

  it("lists only the date of birth as missing when a PA answering a request has everything else", async () => {
    routeApplicationPageRequests({
      "GET /api/me/applications": successResponse([
        makeApplication({
          status: "info_requested",
          request_note: "Upload your NCCPA certificate.",
          requested_at: "2026-10-19T15:00:00Z",
          resubmit_by: "2026-12-13",
          claimed_license_number: "PA-9",
          claimed_license_expires_on: "2027-01-31",
        }),
      ]),
      "GET /api/me/profile": successResponse(
        makeProfile({
          residence: {
            line1: "1 Main Street",
            line2: null,
            city: "Topeka",
            region: "KS",
            postal_code: "66601",
            country_code: "US",
          },
          nccpa_certification_number: "1234567",
          verified: verifiedByKansas("nccpa_certification_number"),
        }),
      ),
    });
    render(<Page />);

    await userEvent.click(
      await screen.findByRole("button", { name: "Continue" }),
    );

    expect(
      await errorSummaryLinks("Complete these items to continue:"),
    ).toEqual(["Enter your date of birth."]);
  });

  it("asks for a last name when another name has only a first name", async () => {
    const fetchSpy = routeApplicationPageRequests();
    render(<Page />);
    await startApplicationAndFillEveryField();
    await userEvent.type(
      screen.getByRole("textbox", { name: /^First name/ }),
      "Jo",
    );

    await userEvent.click(screen.getByRole("button", { name: "Continue" }));

    expect(
      await errorSummaryLinks("Complete these items to continue:"),
    ).toEqual([
      "Enter a last name for the other name, or leave the other name blank.",
    ]);
    expect(
      screen.getByRole("textbox", { name: /^Last name/ }),
    ).toHaveAccessibleDescription(
      "Enter a last name for the other name, or leave the other name blank.",
    );
    expect(
      await requestBodiesSentTo(fetchSpy, "PATCH /api/me/profile"),
    ).toEqual([]);
  });

  it("says the state isn't taking applications when creating the application answers STATE_NOT_LIVE", async () => {
    routeApplicationPageRequests({
      "POST /api/me/applications": errorResponse("STATE_NOT_LIVE"),
    });
    render(<Page />);
    await startApplicationAndFillEveryField();

    await userEvent.click(screen.getByRole("button", { name: "Continue" }));

    expect(
      await screen.findByText(
        "That state isn't taking applications. Choose another state.",
      ),
    ).toBeInTheDocument();
    expect(push).not.toHaveBeenCalled();
  });

  it.each([
    ["the API refuses", errorResponse("VALIDATION_ERROR", 422)],
    ["the API answers with no code", new Response(null, { status: 500 })],
  ])("says the answers were not saved when %s", async (_, answer) => {
    routeApplicationPageRequests({ "PATCH /api/me/profile": answer });
    render(<Page />);
    await startApplicationAndFillEveryField();

    await userEvent.click(screen.getByRole("button", { name: "Continue" }));

    expect(
      await screen.findByText("We couldn't save your answers. Try again."),
    ).toBeInTheDocument();
  });

  it("says the answers were not saved when the network fails", async () => {
    routeApplicationPageRequests();
    render(<Page />);
    await startApplicationAndFillEveryField();
    vi.mocked(globalThis.fetch).mockRejectedValue(new TypeError("offline"));

    await userEvent.click(screen.getByRole("button", { name: "Continue" }));

    expect(
      await screen.findByText("We couldn't save your answers. Try again."),
    ).toBeInTheDocument();
  });

  it("says the application cannot be loaded when its state is not listed", async () => {
    routeApplicationPageRequests({
      "GET /api/me/applications": successResponse([
        makeApplication({ qualifying_license_state_code: "ZZ" }),
      ]),
    });
    render(<Page />);

    expect(
      await screen.findByText(
        "We couldn't load your application. Try again later.",
      ),
    ).toBeInTheDocument();
  });

  it("says the application cannot be loaded when the profile request answers 404", async () => {
    routeApplicationPageRequests({
      "GET /api/me/profile": errorResponse("NOT_FOUND", 404),
    });
    render(<Page />);

    expect(
      await screen.findByText(
        "We couldn't load your application. Try again later.",
      ),
    ).toBeInTheDocument();
  });

  // Protects against an earlier load, answered late, replacing what a later load showed.
  it.each([
    [
      "is answered with a draft application",
      successResponse([makeApplication()]),
    ],
    ["fails", errorResponse("NOT_FOUND", 404)],
  ])(
    "keeps showing the second load's introduction, with no form and no error, when the first load %s after it",
    async (_howTheFirstLoadEnds, firstLoadAnswer) => {
      const firstLoad = makePendingResponse();
      routeApplicationPageRequests({
        "GET /api/me/applications": [
          firstLoad.waitForAnswer,
          successResponse([]),
        ],
      });
      const { rerender } = render(<Page />);
      router = { push, replace };
      rerender(<Page />);
      await screen.findByRole("heading", {
        level: 1,
        name: "Join the PA Compact",
      });

      firstLoad.answerWith(firstLoadAnswer);
      await letAnsweredRequestsFinish();

      expect(
        screen.getByRole("heading", { level: 1, name: "Join the PA Compact" }),
      ).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Continue" })).toBeNull();
      expect(
        screen.queryByText(
          "We couldn't load your application. Try again later.",
        ),
      ).toBeNull();
    },
  );
});
