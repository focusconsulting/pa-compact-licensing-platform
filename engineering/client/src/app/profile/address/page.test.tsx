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
import { signInAsPa } from "src/tests/profile";
import Page from "./page";

vi.mock("src/lib/auth");
vi.mock("src/contexts/AuthContext");
const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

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

function routeAddressPage(overrides: Record<string, Response> = {}) {
  return routeFetch({
    "GET /api/me/profile": successResponse(
      makeProfile({ residence: SAVED_ADDRESS }),
    ),
    "GET /api/public/states": successResponse(STATES),
    "PATCH /api/me/profile": successResponse(makeProfile()),
    ...overrides,
  });
}

describe("Change your primary residence address", () => {
  it("says legal papers can be sent to the address, which cannot be a post office, and offers Cancel back to the profile", async () => {
    routeAddressPage();
    render(<Page />);

    expect(
      await screen.findByRole("textbox", { name: "Street address *" }),
    ).toHaveAccessibleDescription(
      "Cannot be a post office or commercial address.",
    );
    expect(
      screen.getByText(
        "You agree that the PA Compact Commission and participating states can send service of process and legal documents about your compact participation and practice privileges by mail to this address.",
      ),
    ).toBeVisible();
    expect(screen.getByRole("link", { name: "Cancel" })).toHaveAttribute(
      "href",
      "/profile",
    );
  });

  it("saves the changed address and goes back to the profile", async () => {
    const spy = routeAddressPage();
    const { container } = render(<Page />);

    const street = await screen.findByRole("textbox", {
      name: "Street address *",
    });
    expect(street).toHaveValue("100 Sample Street");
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
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() =>
      expect(push).toHaveBeenCalledWith("/profile?saved=address"),
    );
    expect(await requestBodiesSentTo(spy, "PATCH /api/me/profile")).toEqual([
      {
        residence: {
          ...SAVED_ADDRESS,
          line1: "200 Other Street",
          line2: "Apt 3",
          region: "OK",
        },
      },
    ]);
    await expectNoAxeViolations(container);
  });

  it("lists the empty required fields and saves nothing", async () => {
    const spy = routeAddressPage({
      "GET /api/me/profile": successResponse(makeProfile()),
    });
    render(<Page />);

    await userEvent.click(await screen.findByRole("button", { name: "Save" }));

    expect(await errorSummaryLinks("Complete these items to save:")).toEqual([
      "Enter your street address.",
      "Enter your city.",
      "Select your state.",
      "Enter your ZIP code.",
    ]);
    expect(await requestBodiesSentTo(spy, "PATCH /api/me/profile")).toEqual([]);
  });

  it("says when the address couldn't be saved, and stays on the page", async () => {
    routeAddressPage({
      "PATCH /api/me/profile": errorResponse("INTERNAL_ERROR", 500),
    });
    render(<Page />);

    await userEvent.click(await screen.findByRole("button", { name: "Save" }));

    expect(
      await screen.findByText("We couldn't save your changes. Try again."),
    ).toBeVisible();
    expect(screen.getByRole("button", { name: "Save" })).toBeEnabled();
    expect(push).not.toHaveBeenCalled();
  });

  it("asks the PA to check the address when the API refuses it, and stays on the page", async () => {
    routeAddressPage({
      "PATCH /api/me/profile": errorResponse("VALIDATION_ERROR", 422),
    });
    render(<Page />);

    await userEvent.click(await screen.findByRole("button", { name: "Save" }));

    expect(
      await screen.findByText(
        "We couldn't save this address. Check each line and save again.",
      ),
    ).toBeVisible();
    expect(push).not.toHaveBeenCalled();
  });

  it("tells the browser what each field asks for, so it can fill them in", async () => {
    routeAddressPage();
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

  it("says when the address couldn't be loaded, with no form", async () => {
    routeAddressPage({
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
