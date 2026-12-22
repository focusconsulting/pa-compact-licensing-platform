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
import { signInAsPa } from "src/tests/profile";
import { meResponse, renderSignedIn, signInAsStaff } from "src/tests/staff";
import { currentUser } from "src/tests/stubApi";
import Page from "./page";

vi.mock("src/lib/auth");
vi.mock("src/contexts/AuthContext");
let query = "";
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams(query),
}));

beforeEach(() => {
  vi.clearAllMocks();
  query = "";
  signInAsPa();
});

function routeProfile(
  profile: Response,
  dashboard = successResponse(makeDashboardWithLicense()),
) {
  routeFetch({
    "GET /api/me": successResponse(currentUser()),
    "GET /api/me/profile": profile,
    "GET /api/me/dashboard": dashboard,
    "GET /api/public/states": successResponse(STATES),
  });
}

/** Each row of the first list after `heading`, as its label, then its value and any hint, then any link. */
function rowsUnder(heading: string) {
  let list = screen.getByRole("heading", { name: heading }).nextElementSibling;
  while (list && list.tagName !== "DL") list = list.nextElementSibling;
  return within(list as HTMLElement)
    .getAllByRole("term")
    .map((term) =>
      [
        term,
        ...within(term.parentElement as HTMLElement).getAllByRole("definition"),
      ].map((cell) => cell.textContent),
    );
}

describe("Your profile", () => {
  it("shows a verified PA their details, with Change only beside their email, password, address, and phone", async () => {
    routeProfile(successResponse(makeVerifiedProfile()));
    const { container } = renderSignedIn(<Page />);

    const verifiedHeading = "Verified by Kansas on Oct 20, 2026";
    await screen.findByRole("heading", { name: verifiedHeading });
    expect(rowsUnder("Signing in")).toEqual([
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
    expect(
      screen.getByRole("link", { name: "If you lose it Sign-in code" }),
    ).toHaveAttribute("href", "/cant-get-a-code");
    expect(rowsUnder("Your contact details")).toEqual([
      [
        "Primary residence address",
        "100 Sample StreetApt 2Sample City, KS 66601",
        "Change Primary residence address",
      ],
      ["Telephone", "(785) 555-0100", "Change Telephone"],
    ]);
    expect(
      screen.getByText(
        "If you move, change your primary residence address here within 30 days of the change.",
      ),
    ).toBeVisible();
    expect(rowsUnder(verifiedHeading)).toEqual([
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
    expect(
      screen.getByText("To change any of these, update them with Kansas."),
    ).toBeVisible();
    expect(
      screen.getByRole("link", { name: "Change Primary residence address" }),
    ).toHaveAttribute("href", "/profile/address");
    expect(
      screen.getByRole("link", { name: "Change Telephone" }),
    ).toHaveAttribute("href", "/profile/phone");
    expect(
      screen.getByRole("link", { name: "Change Email address" }),
    ).toHaveAttribute("href", "/profile/email");
    expect(
      screen.getByRole("link", { name: "Change Password" }),
    ).toHaveAttribute("href", "/profile/password");
    await expectNoAxeViolations(container);
  });

  it("dates the verified details by the latest one Kansas verified", async () => {
    const profile = makeVerifiedProfile();
    profile.verified.date_of_birth = {
      ...profile.verified.date_of_birth,
      verified_at: "2026-11-02T15:00:00Z",
    };
    routeProfile(successResponse(profile));
    renderSignedIn(<Page />);

    expect(
      await screen.findByRole("heading", {
        name: "Verified by Kansas on Nov 2, 2026",
      }),
    ).toBeVisible();
  });

  it("shows a PA no state has verified their contact details, with no verified details or license", async () => {
    routeProfile(
      successResponse(makeProfile({ nccpa_certification_number: "1234567" })),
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
    expect(rowsUnder("Your contact details")).toEqual([
      [
        "Primary residence address",
        "Not entered",
        "Change Primary residence address",
      ],
      ["Telephone", "Not entered", "Change Telephone"],
    ]);
    expect(screen.queryByText(/^Verified by/)).toBeNull();
    expect(screen.queryByText("1234567")).toBeNull();
    expect(screen.queryByText("Kansas, PA-000123")).toBeNull();
    expect(
      screen.getByText(
        "To change your state of qualifying license, contact the PA Compact Commission at {data system email}. Your current Compact Privileges end when a new state of qualifying license is approved.",
      ),
    ).toBeVisible();
  });

  it.each([
    ["address", "Your address is saved."],
    [
      "email",
      "Your email address is changed. Use it the next time you sign in.",
    ],
    ["password", "Your password is changed."],
  ])("says what was saved after the %s page", async (detail, message) => {
    query = `saved=${detail}`;
    routeProfile(successResponse(makeProfile()));
    renderSignedIn(<Page />);

    expect(await screen.findByText(message)).toBeVisible();
  });

  it("shows no saved alert for a detail it does not know", async () => {
    query = "saved=name";
    routeProfile(successResponse(makeProfile()));
    renderSignedIn(<Page />);

    await screen.findByRole("heading", { name: "Your contact details" });
    expect(screen.queryByText(/is saved/)).toBeNull();
  });

  it("says when the profile couldn't be loaded", async () => {
    routeProfile(errorResponse("NOT_FOUND", 404));
    renderSignedIn(<Page />);

    expect(
      await screen.findByText(
        "We couldn't load your profile. Try again later.",
      ),
    ).toBeVisible();
  });
});

describe("Your profile, for staff", () => {
  beforeEach(() => signInAsStaff());

  it("shows their name and email, says an administrator changes them, and offers Change only beside the password", async () => {
    routeFetch({ "GET /api/me": meResponse("KS") });
    const { container } = renderSignedIn(<Page />);

    await screen.findByText("Taylor Sample");
    expect(
      screen.getAllByRole("term").map((term) => [
        term.textContent,
        ...within(term.parentElement as HTMLElement)
          .getAllByRole("definition")
          .map((cell) => cell.textContent),
      ]),
    ).toEqual([
      ["Name", "Taylor Sample"],
      [
        "Email address",
        "staff@example.orgYou sign in with this email address.",
      ],
      ["Password", "••••••••", "Change Password"],
    ]);
    expect(
      screen.getByText(
        "To change your name or email address, contact your administrator.",
      ),
    ).toBeVisible();
    expect(
      screen.getByRole("link", { name: "Change Password" }),
    ).toHaveAttribute("href", "/profile/password");
    await expectNoAxeViolations(container);
  });

  it("says a staff member with no name on file has none entered", async () => {
    routeFetch({
      "GET /api/me": successResponse({
        ...currentUser(),
        given_name: null,
        family_name: null,
        role: "state_staff",
        state_code: "KS",
        permissions: ["read_general"],
      }),
    });
    renderSignedIn(<Page />);

    expect(await screen.findByText("Not entered")).toBeVisible();
  });

  it("says their password is changed after the password page", async () => {
    query = "saved=password";
    routeFetch({ "GET /api/me": meResponse(null) });
    renderSignedIn(<Page />);

    expect(await screen.findByText("Your password is changed.")).toBeVisible();
    expect(await screen.findByText("Taylor Sample")).toBeVisible();
  });

  it("says when the signed-in user couldn't be loaded", async () => {
    routeFetch({ "GET /api/me": errorResponse("INTERNAL_ERROR", 500) });
    renderSignedIn(<Page />);

    expect(
      await screen.findByText(
        "We couldn't load your profile. Try again later.",
      ),
    ).toBeVisible();
  });
});
