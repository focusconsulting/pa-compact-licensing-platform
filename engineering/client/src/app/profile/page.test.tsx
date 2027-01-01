import { screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  STATES,
  errorResponse,
  makeDashboardWithLicense,
  makeProfile,
  makeVerifiedProfile,
  successResponse,
} from "src/tests/application";
import { expectNoAxeViolations } from "src/tests/axe";
import { routeFetch } from "src/tests/fetch";
import { signInAsPa } from "src/tests/signIn";
import {
  currentUserResponseForStaff,
  makeStaffUser,
  renderSignedIn,
  signInAsStaff,
} from "src/tests/staff";
import { makeCurrentUser } from "src/tests/stubApi";
import Page from "./page";

vi.mock("src/lib/auth");
vi.mock("src/contexts/AuthContext");
/** What follows the `?` in the page's address. */
let addressQuery = "";
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams(addressQuery),
}));

beforeEach(() => {
  vi.clearAllMocks();
  addressQuery = "";
  signInAsPa();
});

/**
 * Answers the page's requests for the PA Jordan Sample with `profileResponse` as the profile
 * and `dashboardResponse` as the dashboard, which is where the page reads the license from. The
 * dashboard has a Kansas license that Kansas verified unless another is given.
 */
function routePaProfilePageRequests(
  profileResponse: Response,
  dashboardResponse = successResponse(makeDashboardWithLicense()),
) {
  routeFetch({
    "GET /api/me": successResponse(makeCurrentUser()),
    "GET /api/me/profile": profileResponse,
    "GET /api/me/dashboard": dashboardResponse,
    "GET /api/public/states": successResponse(STATES),
  });
}

/** The text of each row of the lists of details inside `area`: its label, then its value with any hint, then any link. */
function getRowTextsWithin(area: HTMLElement) {
  return within(area)
    .getAllByRole("term")
    .map((term) =>
      [
        term,
        ...within(term.parentElement as HTMLElement).getAllByRole("definition"),
      ].map((cell) => cell.textContent),
    );
}

/** The text of each row of the first list after the heading named `heading`, as `getRowTextsWithin` gives it. */
function getRowTextsUnderHeading(heading: string) {
  let list = screen.getByRole("heading", { name: heading }).nextElementSibling;
  while (list && list.tagName !== "DL") list = list.nextElementSibling;
  return getRowTextsWithin(list as HTMLElement);
}

/** The address each link named in `linkNames` leads to, by the link's name. */
const getHrefsOfLinks = (linkNames: string[]) =>
  Object.fromEntries(
    linkNames.map((name) => [
      name,
      screen.getByRole("link", { name }).getAttribute("href"),
    ]),
  );

describe("the profile page, for a PA", () => {
  it("lists the email address, password and sign-in code under Signing in, each with its link", async () => {
    routePaProfilePageRequests(successResponse(makeVerifiedProfile()));
    const { container } = renderSignedIn(<Page />);

    await screen.findByRole("heading", { name: "Your contact details" });
    expect(getRowTextsUnderHeading("Signing in")).toEqual([
      [
        "Email address",
        "jordan.sample@example.comYou sign in with this email address, and the PA Compact Commission emails you here.",
        "Change Email address",
      ],
      ["Password", "••••••••", "Change Password"],
      [
        "Sign-in code",
        "From the authenticator app on your phone",
        "If you lose it Sign-in code",
      ],
    ]);
    await expectNoAxeViolations(container);
  });

  it("lists the address and telephone number the PA entered under Your contact details, each with a Change link", async () => {
    routePaProfilePageRequests(successResponse(makeVerifiedProfile()));
    renderSignedIn(<Page />);

    await screen.findByRole("heading", { name: "Your contact details" });
    expect(getRowTextsUnderHeading("Your contact details")).toEqual([
      [
        "Primary residence address",
        "100 Sample StreetApt 2Sample City, KS 66601",
        "Change Primary residence address",
      ],
      ["Telephone", "(785) 555-0100", "Change Telephone"],
    ]);
  });

  it("shows Not entered for the address and telephone number of a PA who has entered neither", async () => {
    routePaProfilePageRequests(
      successResponse(makeProfile({ residence: null, phone: null })),
    );
    renderSignedIn(<Page />);

    await screen.findByRole("heading", { name: "Your contact details" });
    expect(getRowTextsUnderHeading("Your contact details")).toEqual([
      [
        "Primary residence address",
        "Not entered",
        "Change Primary residence address",
      ],
      ["Telephone", "Not entered", "Change Telephone"],
    ]);
  });

  it("links each Change link to the page that changes that detail, and If you lose it to the page for a person who can't get a code", async () => {
    routePaProfilePageRequests(successResponse(makeVerifiedProfile()));
    renderSignedIn(<Page />);

    await screen.findByRole("heading", { name: "Your contact details" });
    expect(
      getHrefsOfLinks([
        "Change Email address",
        "Change Password",
        "If you lose it Sign-in code",
        "Change Primary residence address",
        "Change Telephone",
      ]),
    ).toEqual({
      "Change Email address": "/profile/email",
      "Change Password": "/profile/password",
      "If you lose it Sign-in code": "/cant-get-a-code",
      "Change Primary residence address": "/profile/address",
      "Change Telephone": "/profile/phone",
    });
  });

  it("tells the PA to change their address within 30 days of moving", async () => {
    routePaProfilePageRequests(successResponse(makeVerifiedProfile()));
    renderSignedIn(<Page />);

    expect(
      await screen.findByText(
        "If you move, change your primary residence address here within 30 days of the change.",
      ),
    ).toBeVisible();
  });

  it("lists the details Kansas verified on Oct 20, 2026 under that date, with no Change link beside any", async () => {
    routePaProfilePageRequests(successResponse(makeVerifiedProfile()));
    renderSignedIn(<Page />);

    const verifiedHeading = "Verified by Kansas on Oct 20, 2026";
    await screen.findByRole("heading", { name: verifiedHeading });
    expect(getRowTextsUnderHeading(verifiedHeading)).toEqual([
      ["Full legal name", "Jordan Lee Sample Jr."],
      ["Date of birth", "Mar 14, 1988"],
      ["Other names", "Jordan Smith"],
      ["License", "Kansas, PA-000123"],
      ["PA program", "Sample University PA Program"],
      ["Graduation year", "2014"],
      ["Current NCCPA certification number", "1234567"],
      ["NCCPA certification status", "Certified"],
      ["NCCPA certification expiration date", "Dec 31, 2027"],
    ]);
  });

  it("tells the PA to change the details Kansas verified with Kansas", async () => {
    routePaProfilePageRequests(successResponse(makeVerifiedProfile()));
    renderSignedIn(<Page />);

    expect(
      await screen.findByText(
        "To change any of these, update them with Kansas.",
      ),
    ).toBeVisible();
  });

  it("heads the verified details with Nov 2, 2026 when Kansas verified the date of birth then and the rest on Oct 20, 2026", async () => {
    const profile = makeVerifiedProfile();
    profile.verified.date_of_birth = {
      ...profile.verified.date_of_birth,
      verified_at: "2026-11-02T15:00:00Z",
    };
    routePaProfilePageRequests(successResponse(profile));
    renderSignedIn(<Page />);

    expect(
      await screen.findByRole("heading", {
        name: "Verified by Kansas on Nov 2, 2026",
      }),
    ).toBeVisible();
  });

  it("shows no verified details, NCCPA number or license for a PA whose details and license no state has verified", async () => {
    routePaProfilePageRequests(
      successResponse(
        makeProfile({ nccpa_certification_number: "1234567", verified: {} }),
      ),
      successResponse(
        makeDashboardWithLicense({
          state_code: "KS",
          license_number: "PA-000123",
          expires_on: "2027-06-30",
          status: "active",
          verified_at: null,
        }),
      ),
    );
    renderSignedIn(<Page />);

    await screen.findByRole("heading", { name: "Your contact details" });
    expect(screen.queryByText(/^Verified by/)).toBeNull();
    expect(screen.queryByText("1234567")).toBeNull();
    expect(screen.queryByText("Kansas, PA-000123")).toBeNull();
  });

  it("tells the PA to contact the Commission to change their state of qualifying license", async () => {
    routePaProfilePageRequests(successResponse(makeProfile()));
    renderSignedIn(<Page />);

    expect(
      await screen.findByText(
        "To change your state of qualifying license, contact the PA Compact Commission at {data system email}. Your current Compact Privileges end when a new state of qualifying license is approved.",
      ),
    ).toBeVisible();
  });

  it.each([
    ["address", "Your address is saved."],
    ["phone", "Your telephone number is saved."],
    [
      "email",
      "Your email address is changed. Use it the next time you sign in.",
    ],
    ["password", "Your password is changed."],
  ])(
    "when the page's address ends with ?saved=%s, says: %s",
    async (savedDetail, message) => {
      addressQuery = `saved=${savedDetail}`;
      routePaProfilePageRequests(successResponse(makeProfile()));
      renderSignedIn(<Page />);

      expect(await screen.findByText(message)).toBeVisible();
    },
  );

  it("says nothing was saved when the page's address ends with ?saved=name, which is not a detail a PA changes here", async () => {
    addressQuery = "saved=name";
    routePaProfilePageRequests(successResponse(makeProfile()));
    renderSignedIn(<Page />);

    await screen.findByRole("heading", { name: "Your contact details" });
    expect(screen.queryByText(/is saved|is changed/)).toBeNull();
  });

  it("says the profile couldn't be loaded when the API has no profile for the PA", async () => {
    routePaProfilePageRequests(errorResponse("NOT_FOUND", 404));
    renderSignedIn(<Page />);

    expect(
      await screen.findByText(
        "We couldn't load your profile. Try again later.",
      ),
    ).toBeVisible();
  });
});

describe("the profile page, for a staff member", () => {
  beforeEach(() => signInAsStaff());

  it("lists the staff member's name, email address and password, with a Change link beside the password alone", async () => {
    routeFetch({ "GET /api/me": currentUserResponseForStaff("KS") });
    const { container } = renderSignedIn(<Page />);

    await screen.findByText("Taylor Sample");
    expect(getRowTextsWithin(container)).toEqual([
      ["Name", "Taylor Sample"],
      [
        "Email address",
        "staff@example.orgYou sign in with this email address.",
      ],
      ["Password", "••••••••", "Change Password"],
    ]);
    await expectNoAxeViolations(container);
  });

  it("tells the staff member to contact their administrator to change their name or email address", async () => {
    routeFetch({ "GET /api/me": currentUserResponseForStaff("KS") });
    renderSignedIn(<Page />);

    expect(
      await screen.findByText(
        "To change your name or email address, contact your administrator.",
      ),
    ).toBeVisible();
  });

  it("links Change Password to the page that changes the password", async () => {
    routeFetch({ "GET /api/me": currentUserResponseForStaff("KS") });
    renderSignedIn(<Page />);

    expect(
      await screen.findByRole("link", { name: "Change Password" }),
    ).toHaveAttribute("href", "/profile/password");
  });

  it("shows Not entered as the name of a staff member whose name the API does not have", async () => {
    routeFetch({
      "GET /api/me": successResponse({
        ...makeStaffUser("KS"),
        given_name: null,
        family_name: null,
      }),
    });
    renderSignedIn(<Page />);

    expect(await screen.findByText("Not entered")).toBeVisible();
  });

  it("says the password is changed when the page's address ends with ?saved=password", async () => {
    addressQuery = "saved=password";
    routeFetch({ "GET /api/me": currentUserResponseForStaff(null) });
    renderSignedIn(<Page />);

    expect(await screen.findByText("Your password is changed.")).toBeVisible();
  });

  it("says the profile couldn't be loaded when the API fails to give the signed-in user", async () => {
    routeFetch({ "GET /api/me": errorResponse("INTERNAL_ERROR", 500) });
    renderSignedIn(<Page />);

    expect(
      await screen.findByText(
        "We couldn't load your profile. Try again later.",
      ),
    ).toBeVisible();
  });
});
