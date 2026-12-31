import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { errorResponse, successResponse } from "src/tests/application";
import { expectNoAxeViolations } from "src/tests/axe";
import { requestBodiesSentTo, routeFetch } from "src/tests/fetch";
import { makeStateSettings, TEXAS_STATUS } from "src/tests/settings";
import {
  currentUserResponseForStaff,
  renderSignedIn,
  signInAsStaff,
} from "src/tests/staff";
import Page from "./page";

vi.mock("src/lib/auth");
vi.mock("src/contexts/AuthContext");
/** The query string of the page's address, which names the state to show. */
let addressQuery = "code=TX";
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams(addressQuery),
}));

/** The settings of Texas, which is not a member and has no fee, link or contact yet. */
const TEXAS_SETTINGS = makeStateSettings({
  status: TEXAS_STATUS,
  privilege_fee_cents: null,
  practice_requirements_url: null,
  administrator: null,
});

beforeEach(() => {
  vi.clearAllMocks();
  addressQuery = "code=TX";
  signInAsStaff();
});

/** The answer to `GET /api/me` for a Commission staff member. */
const COMMISSION_STAFF_RESPONSE = currentUserResponseForStaff(null);

describe("a state's settings, for the Commission", () => {
  it("saves Texas as a member since the date the Commission enters", async () => {
    const fetchSpy = routeFetch({
      "GET /api/me": COMMISSION_STAFF_RESPONSE,
      "GET /api/commission/states/TX": successResponse(TEXAS_SETTINGS),
      "PUT /api/commission/states/TX": successResponse(TEXAS_SETTINGS),
    });
    const { container } = renderSignedIn(<Page />);

    const memberSinceGroup = within(
      await screen.findByRole("group", { name: "Member since" }),
    );
    await userEvent.selectOptions(memberSinceGroup.getByRole("combobox"), "03");
    const [day, year] = memberSinceGroup.getAllByRole("textbox");
    await userEvent.type(day, "1");
    await userEvent.type(year, "2026");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));

    await waitFor(async () =>
      expect(
        await requestBodiesSentTo(fetchSpy, "PUT /api/commission/states/TX"),
      ).toEqual([
        {
          member_effective_on: "2026-03-01",
          can_be_qualifying_license_state: false,
          can_be_qualifying_license_state_note: null,
          privilege_fee_cents: null,
          jurisprudence_requirement: "attestation",
          supervision_agreement_requirement: "none",
          prescriptive_authority_requirement: "none",
          other_compliance_requirement: "none",
          practice_requirements_url: null,
          applications_emails: ["licensing@ks.example"],
          privileges_emails: ["privileges@ks.example"],
          discipline_emails: ["enforcement@ks.example"],
          administrator: null,
        },
      ]),
    );
    await expectNoAxeViolations(container);
  });

  it("says the settings couldn't be loaded, and asks the API for no state, when the address names no state", async () => {
    addressQuery = "";
    const fetchSpy = routeFetch({ "GET /api/me": COMMISSION_STAFF_RESPONSE });
    renderSignedIn(<Page />);

    expect(
      await screen.findByText(
        "The settings couldn't be loaded. Refresh the page to try again.",
      ),
    ).toBeVisible();
    expect(
      fetchSpy.mock.calls.map(
        ([input]) => new URL((input as Request).url).pathname,
      ),
    ).toEqual(["/api/me"]);
  });

  it("tells a state's administrator that only the Commission can open it", async () => {
    const fetchSpy = routeFetch({
      "GET /api/me": currentUserResponseForStaff("KS", [
        "read_general",
        "admin",
      ]),
    });
    renderSignedIn(<Page />);

    expect(
      await screen.findByText(
        "Only the Commission can change another state's settings.",
      ),
    ).toBeVisible();
    // Only the call for the signed-in user: the page never asks for the state's settings.
    expect(fetchSpy).toHaveBeenCalledTimes(1);
  });

  it("says the settings couldn't be loaded when the API has no such state", async () => {
    addressQuery = "code=ZZ";
    routeFetch({
      "GET /api/me": COMMISSION_STAFF_RESPONSE,
      "GET /api/commission/states/ZZ": errorResponse("NOT_FOUND", 404),
    });
    renderSignedIn(<Page />);

    expect(
      await screen.findByText(
        "The settings couldn't be loaded. Refresh the page to try again.",
      ),
    ).toBeVisible();
  });
});
