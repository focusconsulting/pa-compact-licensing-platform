import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  errorResponse,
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

beforeEach(() => {
  vi.clearAllMocks();
  signInAsPa();
});

/**
 * Answers the page's requests: a profile whose telephone number is 7855550100, and a save the
 * API accepts, unless `overrides` gives another answer for a route.
 */
function routePhonePageRequests(overrides: Record<string, Response> = {}) {
  return routeFetch({
    "GET /api/me/profile": successResponse(
      makeProfile({ phone: "7855550100" }),
    ),
    "PATCH /api/me/profile": successResponse(makeProfile()),
    ...overrides,
  });
}

/** Replaces what is in the Telephone field with `phone`, which may be empty, and presses Save. */
async function replacePhoneAndPressSave(phone: string) {
  const field = await screen.findByRole("textbox", { name: "Telephone *" });
  await userEvent.clear(field);
  if (phone) await userEvent.type(field, phone);
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
}

describe("the page where a PA changes their telephone number", () => {
  it("shows the saved number 7855550100 in the field as (785) 555-0100", async () => {
    routePhonePageRequests({
      "GET /api/me/profile": successResponse(
        makeProfile({ phone: "7855550100" }),
      ),
    });
    const { container } = render(<Page />);

    expect(
      await screen.findByRole("textbox", { name: "Telephone *" }),
    ).toHaveValue("(785) 555-0100");
    await expectNoAxeViolations(container);
  });

  it("shows an empty field to a PA with no telephone number", async () => {
    routePhonePageRequests({
      "GET /api/me/profile": successResponse(makeProfile({ phone: null })),
    });
    render(<Page />);

    expect(
      await screen.findByRole("textbox", { name: "Telephone *" }),
    ).toHaveValue("");
  });

  it("tells the browser the field asks for a telephone number, so it can fill it in", async () => {
    routePhonePageRequests();
    render(<Page />);

    expect(
      await screen.findByRole("textbox", { name: "Telephone *" }),
    ).toHaveAttribute("autocomplete", "tel");
  });

  it("sends the number as the PA typed it when the PA presses Save", async () => {
    const fetchSpy = routePhonePageRequests();
    render(<Page />);

    await replacePhoneAndPressSave("316-555-0199");

    await waitFor(() => expect(routerPush).toHaveBeenCalled());
    expect(
      await requestBodiesSentTo(fetchSpy, "PATCH /api/me/profile"),
    ).toEqual([{ phone: "316-555-0199" }]);
  });

  it("goes back to the profile, which says the number is saved, when the API accepts the number", async () => {
    routePhonePageRequests();
    render(<Page />);

    await replacePhoneAndPressSave("316-555-0199");

    await waitFor(() =>
      expect(routerPush).toHaveBeenCalledWith("/profile?saved=phone"),
    );
  });

  it("asks for a number, and saves nothing, when the PA presses Save with the field empty", async () => {
    const fetchSpy = routePhonePageRequests();
    render(<Page />);

    await replacePhoneAndPressSave("");

    // The message shows twice: in the list of things to fix, and beside the field.
    expect(
      await screen.findAllByText("Enter your telephone number."),
    ).toHaveLength(2);
    expect(
      await requestBodiesSentTo(fetchSpy, "PATCH /api/me/profile"),
    ).toEqual([]);
  });

  it("asks for a US number with 10 digits, and stays on the page, when the API refuses the number entered", async () => {
    routePhonePageRequests({
      "PATCH /api/me/profile": errorResponse("VALIDATION_ERROR", 422),
    });
    render(<Page />);

    await replacePhoneAndPressSave("555-0100");

    // The message shows twice: in the list of things to fix, and beside the field.
    expect(
      await screen.findAllByText(
        "Enter a US telephone number with 10 digits, such as (785) 555-0100.",
      ),
    ).toHaveLength(2);
    expect(routerPush).not.toHaveBeenCalled();
  });

  it("says the changes couldn't be saved, and lets the PA press Save again, when the API fails", async () => {
    routePhonePageRequests({
      "PATCH /api/me/profile": errorResponse("INTERNAL_ERROR", 500),
    });
    render(<Page />);

    await replacePhoneAndPressSave("316-555-0199");

    expect(
      await screen.findByText("We couldn't save your changes. Try again."),
    ).toBeVisible();
    expect(screen.getByRole("button", { name: "Save" })).toBeEnabled();
  });

  it("says the profile couldn't be loaded, and shows no form, when the API has no profile for the PA", async () => {
    routePhonePageRequests({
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
