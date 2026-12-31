import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  APPLICATION_ID,
  STATES,
  errorResponse,
  makeApplication,
  makeProfile,
  successResponse,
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
    await screen.findByRole("textbox", { name: "Address Line 1 *" }),
    "100 Sample Street",
  );
  await userEvent.type(
    screen.getByRole("textbox", { name: "City or town *" }),
    "Sample City",
  );
  await userEvent.selectOptions(
    screen.getByRole("combobox", { name: "State or Province *" }),
    "KS",
  );
  await userEvent.type(
    screen.getByRole("textbox", { name: "ZIP code / Postal code *" }),
    "66601",
  );
  await userEvent.selectOptions(
    screen.getByRole("combobox", { name: "State *" }),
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
      request_note: "Upload your NCCPA certificate.",
      claimed_license_number: "PA-9",
      claimed_license_expires_on: "2027-01-31",
    }),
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
    ).toEqual([{ sql_state_code: "OK" }]);
    expect(
      await requestBodiesSentTo(fetchSpy, `PATCH ${APPLICATION_PATH}`),
    ).toEqual([
      {
        claimed_license_number: "PA-000123",
        claimed_license_expires_on: "2027-12-31",
        sql_state_code: "OK",
      },
    ]);
    await expectNoAxeViolations(container);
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
      await screen.findByRole("textbox", { name: /^Address Line 2/ }),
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

  it("shows the state's request, and no input for the state, when the state asked for information", async () => {
    routeApplicationPageRequests(KANSAS_ASKED_FOR_INFORMATION);
    render(<Page />);

    expect(
      await screen.findByText("Upload your NCCPA certificate."),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("combobox", { name: "State *" }),
    ).not.toBeInTheDocument();
  });

  it("saves the license, and without the state, when answering a request", async () => {
    const fetchSpy = routeApplicationPageRequests(KANSAS_ASKED_FOR_INFORMATION);
    render(<Page />);

    await userEvent.click(
      await screen.findByRole("button", { name: "Continue" }),
    );

    await waitFor(() => expect(push).toHaveBeenCalled());
    expect(
      await requestBodiesSentTo(fetchSpy, `PATCH ${APPLICATION_PATH}`),
    ).toEqual([
      {
        claimed_license_number: "PA-9",
        claimed_license_expires_on: "2027-01-31",
      },
    ]);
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
          verified_fields: [
            "date_of_birth",
            "other_names",
            "nccpa_certification_number",
          ],
        }),
      ),
    });
    render(<Page />);

    expect(await screen.findByText("Mar 14, 1988")).toBeInTheDocument();
    expect(screen.getByText("Jo Smith")).toBeInTheDocument();
    expect(screen.getByText("1234567")).toBeInTheDocument();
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
        makeProfile({ verified_fields: ["other_names"] }),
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
        makeProfile({ verified_fields: ["date_of_birth"] }),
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
      await screen.findByText(/Enter a last name for the other name/),
    ).toBeInTheDocument();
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
