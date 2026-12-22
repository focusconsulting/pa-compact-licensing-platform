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
import { signInAsPa } from "src/tests/profile";
import Page from "./page";

vi.mock("src/lib/auth");
vi.mock("src/contexts/AuthContext");
const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

beforeEach(() => {
  vi.clearAllMocks();
  signInAsPa();
});

function routePhonePage(overrides: Record<string, Response> = {}) {
  return routeFetch({
    "GET /api/me/profile": successResponse(
      makeProfile({ phone: "7855550100" }),
    ),
    "PATCH /api/me/profile": successResponse(makeProfile()),
    ...overrides,
  });
}

async function typePhoneAndSave(phone: string) {
  const field = await screen.findByRole("textbox", { name: "Telephone *" });
  await userEvent.clear(field);
  if (phone) await userEvent.type(field, phone);
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
}

describe("Change your telephone number", () => {
  it("shows the saved number, saves the new one, and goes back to the profile", async () => {
    const spy = routePhonePage();
    const { container } = render(<Page />);

    expect(
      await screen.findByRole("textbox", { name: "Telephone *" }),
    ).toHaveValue("(785) 555-0100");
    await typePhoneAndSave("316-555-0199");

    await waitFor(() =>
      expect(push).toHaveBeenCalledWith("/profile?saved=phone"),
    );
    expect(await requestBodiesSentTo(spy, "PATCH /api/me/profile")).toEqual([
      { phone: "316-555-0199" },
    ]);
    await expectNoAxeViolations(container);
  });

  it("tells the browser the field asks for a telephone number, so it can fill it in", async () => {
    routePhonePage();
    render(<Page />);

    expect(
      await screen.findByRole("textbox", { name: "Telephone *" }),
    ).toHaveAttribute("autocomplete", "tel");
  });

  it("starts empty for a PA with no phone number", async () => {
    routePhonePage({ "GET /api/me/profile": successResponse(makeProfile()) });
    render(<Page />);

    expect(
      await screen.findByRole("textbox", { name: "Telephone *" }),
    ).toHaveValue("");
  });

  it("asks for a number when the field is empty, and saves nothing", async () => {
    const spy = routePhonePage();
    render(<Page />);

    await typePhoneAndSave("");

    expect(
      await screen.findAllByText("Enter your telephone number."),
    ).toHaveLength(2);
    expect(await requestBodiesSentTo(spy, "PATCH /api/me/profile")).toEqual([]);
  });

  it("asks for a US number when the API refuses the one entered", async () => {
    routePhonePage({
      "PATCH /api/me/profile": errorResponse("VALIDATION_ERROR", 422),
    });
    render(<Page />);

    await typePhoneAndSave("555-0100");

    expect(
      await screen.findAllByText(
        "Enter a US telephone number with 10 digits, such as (785) 555-0100.",
      ),
    ).toHaveLength(2);
    expect(push).not.toHaveBeenCalled();
  });

  it("says when the number couldn't be saved for another reason", async () => {
    routePhonePage({
      "PATCH /api/me/profile": errorResponse("INTERNAL_ERROR", 500),
    });
    render(<Page />);

    await typePhoneAndSave("316-555-0199");

    expect(
      await screen.findByText("We couldn't save your changes. Try again."),
    ).toBeVisible();
    expect(screen.getByRole("button", { name: "Save" })).toBeEnabled();
  });

  it("says when the profile couldn't be loaded, with no form", async () => {
    routePhonePage({ "GET /api/me/profile": errorResponse("NOT_FOUND", 404) });
    render(<Page />);

    expect(
      await screen.findByText(
        "We couldn't load your profile. Try again later.",
      ),
    ).toBeVisible();
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
  });
});
