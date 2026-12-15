import { render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  STATES,
  errorResponse,
  makeProfile,
  makeVerifiedProfile,
  successResponse,
} from "src/tests/application";
import { expectNoAxeViolations } from "src/tests/axe";
import { routeFetch } from "src/tests/fetch";
import { signInAsPa } from "src/tests/profile";
import Page from "./page";

vi.mock("src/lib/auth");
vi.mock("src/contexts/AuthContext");
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}));

beforeEach(() => {
  vi.clearAllMocks();
  signInAsPa();
});

function routeProfile(profile: Response) {
  routeFetch({
    "GET /api/me/profile": profile,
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
  it("shows a verified PA how they sign in, their contact details, and what Kansas verified", async () => {
    routeProfile(successResponse(makeVerifiedProfile()));
    const { container } = render(<Page />);

    await screen.findByRole("heading", { name: "Verified by Kansas" });
    expect(rowsUnder("Signing in")).toEqual([
      ["Email address", "jordan.sample@example.com"],
      ["Password", "••••••••"],
      ["Sign-in code", "From your authenticator app"],
    ]);
    expect(rowsUnder("Contact details")).toEqual([
      [
        "Primary residence address",
        "100 Sample StreetApt 2Sample City, KS 66601",
      ],
      ["Phone number", "(785) 555-0100"],
    ]);
    const onOct20 = "Verified on Oct 20, 2026";
    expect(rowsUnder("Verified by Kansas")).toEqual([
      ["Legal name", `Jordan Lee Sample Jr.${onOct20}`],
      ["Date of birth", `Mar 14, 1988${onOct20}`],
      ["Other names", `Jordan Smith${onOct20}`],
      ["PA program", `Sample University PA Program${onOct20}`],
      ["Graduation year", `2014${onOct20}`],
      ["NCCPA certification number", `1234567${onOct20}`],
      ["NCCPA certification status", `Certified${onOct20}`],
      ["NCCPA certification expiration date", `Dec 31, 2027${onOct20}`],
    ]);
    expect(
      screen.getByText("To change any of these, update them with Kansas."),
    ).toBeVisible();
    await expectNoAxeViolations(container);
  });

  it("shows a PA no state has verified their contact details, with no verified details", async () => {
    routeProfile(
      successResponse(makeProfile({ nccpa_certification_number: "1234567" })),
    );
    render(<Page />);

    await screen.findByRole("heading", { name: "Contact details" });
    expect(rowsUnder("Contact details")).toEqual([
      ["Primary residence address", "Not entered"],
      ["Phone number", "Not entered"],
    ]);
    expect(screen.queryByText(/^Verified by/)).toBeNull();
    expect(screen.queryByText("1234567")).toBeNull();
    expect(
      screen.getByRole("heading", { name: "Your state of qualifying license" }),
    ).toBeVisible();
  });

  it("says when the profile couldn't be loaded", async () => {
    routeProfile(errorResponse("NOT_FOUND", 404));
    render(<Page />);

    expect(
      await screen.findByText(
        "We couldn't load your profile. Try again later.",
      ),
    ).toBeVisible();
  });
});
