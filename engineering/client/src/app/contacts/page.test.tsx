import { act, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  type CurrentUser,
  CurrentUserContext,
} from "src/contexts/CurrentUserContext";
import { errorResponse, successResponse } from "src/tests/application";
import { expectNoAxeViolations } from "src/tests/axe";
import { routeFetch } from "src/tests/fetch";
import { getCellTextsByRow } from "src/tests/page";
import { MEMBER_CONTACTS } from "src/tests/settings";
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
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}));

beforeEach(() => {
  vi.clearAllMocks();
  signInAsStaff();
});

/** The rows `MEMBER_CONTACTS` shows as: Kansas with its contact, and Oklahoma with none. */
const MEMBER_CONTACT_ROWS = [
  ["State", "Contact", "Email", "Phone"],
  ["Kansas", "Kai Kansas", "kai@ks.example", "555-0100"],
  ["Oklahoma", "No contact added yet", "", ""],
];

describe("the state contacts page", () => {
  it("shows a state's staff every member state's contact", async () => {
    routeFetch({
      "GET /api/me": currentUserResponseForStaff("OK"),
      "GET /api/states/OK/member-contacts": successResponse(MEMBER_CONTACTS),
    });
    const { container } = renderSignedIn(<Page />);

    expect(
      await screen.findByRole("heading", { level: 1, name: "State contacts" }),
    ).toBeInTheDocument();
    expect(getCellTextsByRow(await screen.findByRole("table"))).toEqual(
      MEMBER_CONTACT_ROWS,
    );
    await expectNoAxeViolations(container);
  });

  it("shows the Commission every member state's contact", async () => {
    routeFetch({
      "GET /api/me": currentUserResponseForStaff(null),
      "GET /api/commission/member-contacts": successResponse(MEMBER_CONTACTS),
    });
    renderSignedIn(<Page />);

    expect(getCellTextsByRow(await screen.findByRole("table"))).toEqual(
      MEMBER_CONTACT_ROWS,
    );
  });

  it("tells staff in a state that is not a member that the page opens once it joins", async () => {
    routeFetch({
      "GET /api/me": currentUserResponseForStaff("NE"),
      "GET /api/states/NE/member-contacts": errorResponse("NOT_FOUND", 404),
    });
    renderSignedIn(<Page />);

    expect(
      await screen.findByText("Not available for your state yet"),
    ).toBeVisible();
    expect(screen.queryByText("Something went wrong")).not.toBeInTheDocument();
  });

  it("tells a PA the page is only for staff, without asking the API", async () => {
    routeFetch({
      "GET /api/me": successResponse(makeCurrentUser({ role: "licensee" })),
    });
    renderSignedIn(<Page />);

    expect(
      await screen.findByText("Only for state and Commission staff"),
    ).toBeVisible();
    // Only the call for the signed-in user: the page never asks for the directory.
    expect(vi.mocked(globalThis.fetch)).toHaveBeenCalledTimes(1);
  });

  it("says the contacts couldn't be loaded when the API fails", async () => {
    routeFetch({
      "GET /api/me": currentUserResponseForStaff("OK"),
      "GET /api/states/OK/member-contacts": errorResponse(
        "INTERNAL_ERROR",
        500,
      ),
    });
    renderSignedIn(<Page />);

    expect(
      await screen.findByText(
        "The state contacts couldn't be loaded. Refresh the page to try again.",
      ),
    ).toBeVisible();
  });

  it("shows only the latest load when the signed-in user changes", async () => {
    // The user changes from Nebraska staff to Oklahoma staff. Nebraska's answer arrives after
    // Oklahoma's, and must not replace Oklahoma's contacts on the page.
    let finishNebraskaLoad: (response: Response) => void = () => {};
    vi.mocked(globalThis.fetch).mockImplementation(async (input) => {
      const path = new URL((input as Request).url).pathname;
      if (path === "/api/states/NE/member-contacts") {
        return new Promise<Response>((resolve) => {
          finishNebraskaLoad = resolve;
        });
      }
      return Response.json({ data: MEMBER_CONTACTS });
    });
    const contactsPageForUser = (user: CurrentUser) => (
      <CurrentUserContext.Provider value={{ user, error: null }}>
        <Page />
      </CurrentUserContext.Provider>
    );
    const { rerender } = render(contactsPageForUser(makeStaffUser("NE")));

    rerender(contactsPageForUser(makeStaffUser("OK")));
    expect(await screen.findByText("Kai Kansas")).toBeInTheDocument();
    await act(async () => {
      finishNebraskaLoad(
        Response.json({ code: "NOT_FOUND", details: [] }, { status: 404 }),
      );
    });

    expect(screen.getByText("Kai Kansas")).toBeInTheDocument();
    expect(
      screen.queryByText("Not available for your state yet"),
    ).not.toBeInTheDocument();
  });
});
