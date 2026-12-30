import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  STATES,
  errorResponse,
  errorSummaryLinks,
  makeProfile,
  successResponse,
} from "src/tests/application";
import { expectNoAxeViolations } from "src/tests/axe";
import { requestBodiesSentTo, routeFetch } from "src/tests/fetch";
import { signInAsPa } from "src/tests/signIn";
import Page from "./page";

vi.mock("src/lib/auth");
vi.mock("src/contexts/AuthContext");
const routerPush = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: routerPush }) }));

const SAVED_ADDRESS = {
  line1: "100 Sample Street",
  line2: null,
  city: "Sample City",
  region: "KS",
  postal_code: "66601",
  country_code: "US",
};

beforeEach(() => {
  vi.clearAllMocks();
  signInAsPa();
});

/**
 * Answers the page's requests: a profile whose address is `SAVED_ADDRESS`, the list of states,
 * and a save the API accepts, unless `overrides` gives another answer for a route.
 */
function routeAddressPageRequests(overrides: Record<string, Response> = {}) {
  return routeFetch({
    "GET /api/me/profile": successResponse(
      makeProfile({ residence: SAVED_ADDRESS }),
    ),
    "GET /api/public/states": successResponse(STATES),
    "PATCH /api/me/profile": successResponse(makeProfile()),
    ...overrides,
  });
}

/** Presses Save once the form has loaded. */
const pressSave = async () =>
  userEvent.click(await screen.findByRole("button", { name: "Save" }));

describe("the page where a PA changes their primary residence address", () => {
  it("says under the street address that it cannot be a post office or commercial address", async () => {
    routeAddressPageRequests();
    const { container } = render(<Page />);

    expect(
      await screen.findByRole("textbox", { name: "Street address *" }),
    ).toHaveAccessibleDescription(
      "Cannot be a post office or commercial address.",
    );
    await expectNoAxeViolations(container);
  });

  it("says the Commission and participating states can send legal documents to the address", async () => {
    routeAddressPageRequests();
    render(<Page />);

    expect(
      await screen.findByText(
        "You agree that the PA Compact Commission and participating states can send service of process and legal documents about your compact participation and practice privileges by mail to this address.",
      ),
    ).toBeVisible();
  });

  it("links Cancel to the profile", async () => {
    routeAddressPageRequests();
    render(<Page />);

    expect(await screen.findByRole("link", { name: "Cancel" })).toHaveAttribute(
      "href",
      "/profile",
    );
  });

  it("shows the street of the PA's saved address in the form", async () => {
    routeAddressPageRequests({
      "GET /api/me/profile": successResponse(
        makeProfile({ residence: SAVED_ADDRESS }),
      ),
    });
    render(<Page />);

    expect(
      await screen.findByRole("textbox", { name: "Street address *" }),
    ).toHaveValue("100 Sample Street");
  });

  it("sends the whole address, with the street, second line and state the PA changed, when the PA presses Save", async () => {
    const fetchSpy = routeAddressPageRequests();
    render(<Page />);

    const street = await screen.findByRole("textbox", {
      name: "Street address *",
    });
    await userEvent.clear(street);
    await userEvent.type(street, "200 Other Street");
    await userEvent.type(
      screen.getByRole("textbox", { name: /Street address line 2/ }),
      "Apt 3",
    );
    await userEvent.selectOptions(
      screen.getByRole("combobox", { name: /^State/ }),
      "OK",
    );
    await pressSave();

    await waitFor(() => expect(routerPush).toHaveBeenCalled());
    expect(
      await requestBodiesSentTo(fetchSpy, "PATCH /api/me/profile"),
    ).toEqual([
      {
        residence: {
          ...SAVED_ADDRESS,
          line1: "200 Other Street",
          line2: "Apt 3",
          region: "OK",
        },
      },
    ]);
  });

  it("goes back to the profile, which says the address is saved, when the API accepts the address", async () => {
    routeAddressPageRequests();
    render(<Page />);

    await pressSave();

    await waitFor(() =>
      expect(routerPush).toHaveBeenCalledWith("/profile?saved=address"),
    );
  });

  it("asks for the street, city, state and ZIP code, and saves nothing, when a PA with no address presses Save", async () => {
    const fetchSpy = routeAddressPageRequests({
      "GET /api/me/profile": successResponse(makeProfile({ residence: null })),
    });
    render(<Page />);

    await pressSave();

    expect(await errorSummaryLinks("Complete these items to save:")).toEqual([
      "Enter your street address.",
      "Enter your city.",
      "Select your state.",
      "Enter your ZIP code.",
    ]);
    expect(
      await requestBodiesSentTo(fetchSpy, "PATCH /api/me/profile"),
    ).toEqual([]);
  });

  it("says the changes couldn't be saved, stays on the page, and lets the PA press Save again, when the API fails", async () => {
    routeAddressPageRequests({
      "PATCH /api/me/profile": errorResponse("INTERNAL_ERROR", 500),
    });
    render(<Page />);

    await pressSave();

    expect(
      await screen.findByText("We couldn't save your changes. Try again."),
    ).toBeVisible();
    expect(screen.getByRole("button", { name: "Save" })).toBeEnabled();
    expect(routerPush).not.toHaveBeenCalled();
  });

  it("asks the PA to check each line of the address, and stays on the page, when the API refuses the address", async () => {
    routeAddressPageRequests({
      "PATCH /api/me/profile": errorResponse("VALIDATION_ERROR", 422),
    });
    render(<Page />);

    await pressSave();

    expect(
      await screen.findByText(
        "We couldn't save this address. Check each line and save again.",
      ),
    ).toBeVisible();
    expect(routerPush).not.toHaveBeenCalled();
  });

  it("tells the browser which part of an address each field asks for, so it can fill them in", async () => {
    routeAddressPageRequests();
    render(<Page />);

    await screen.findByRole("textbox", { name: "Street address *" });
    expect(
      Object.fromEntries(
        [...screen.getAllByRole("textbox"), screen.getByRole("combobox")].map(
          (field) => [field.id, field.getAttribute("autocomplete")],
        ),
      ),
    ).toEqual({
      residenceLine1: "address-line1",
      residenceLine2: "address-line2",
      residenceCity: "address-level2",
      residenceRegion: "address-level1",
      residenceZip: "postal-code",
    });
  });

  it("says the profile couldn't be loaded, and shows no form, when the API has no profile for the PA", async () => {
    routeAddressPageRequests({
      "GET /api/me/profile": errorResponse("NOT_FOUND", 404),
    });
    render(<Page />);

    expect(
      await screen.findByText(
        "We couldn't load your profile. Try again later.",
      ),
    ).toBeVisible();
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
  });
});
