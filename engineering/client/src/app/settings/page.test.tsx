import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import {
  errorResponse,
  errorSummaryLinks,
  successResponse,
} from "src/tests/application";
import { expectNoAxeViolations } from "src/tests/axe";
import { requestBodiesSentTo, routeFetch } from "src/tests/fetch";
import { getCellTextsByRow, giveEveryElementASize } from "src/tests/page";
import {
  KANSAS_STATUS,
  makeCompactSettings,
  makeStateSettings,
  NEBRASKA_STATUS,
  OKLAHOMA_STATUS,
  TEXAS_STATUS,
} from "src/tests/settings";
import {
  currentUserResponseForStaff,
  renderSignedIn,
  signInAsStaff,
} from "src/tests/staff";
import Page from "./page";

vi.mock("src/lib/auth");
vi.mock("src/contexts/AuthContext");
const mockPush = vi.fn();
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: mockPush, replace: vi.fn() }),
}));

// The confirmation dialog needs something it can focus.
beforeAll(giveEveryElementASize);

beforeEach(() => {
  vi.clearAllMocks();
  signInAsStaff();
});

/** The answer to `GET /api/me` for a Commission administrator. */
const COMMISSION_ADMIN_RESPONSE = currentUserResponseForStaff(null);
/** The answer to `GET /api/me` for Kansas's administrator, who holds the `admin` permission there. */
const KANSAS_ADMIN_RESPONSE = currentUserResponseForStaff("KS", [
  "read_general",
  "admin",
]);

describe("the Commission's settings", () => {
  it("shows the Commission's fee, a row for every member state, and the states that can be added", async () => {
    routeFetch({
      "GET /api/me": COMMISSION_ADMIN_RESPONSE,
      "GET /api/commission/settings": successResponse(makeCompactSettings()),
    });
    const { container } = renderSignedIn(<Page />);

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "PA Compact settings",
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("textbox", { name: /^PA Compact fee per Compact/ }),
    ).toHaveValue("10.00");
    // Texas is not a member, so it has no row and is offered as a state to add.
    expect(getCellTextsByRow(screen.getByRole("table"))).toEqual([
      [
        "State",
        "Member since",
        "Live",
        "Can be a state of qualifying license",
        "Settings",
      ],
      ["Kansas", "Jan 1, 2026", "Live", "Yes", "Edit Kansas"],
      ["Nebraska", "Mar 1, 2026", "Make Nebraska live", "Yes", "Edit Nebraska"],
      [
        "Oklahoma",
        "Jan 1, 2026",
        "Not yet",
        "Not yet: background check not in place",
        "Edit Oklahoma",
      ],
    ]);
    expect(
      within(screen.getByRole("combobox", { name: /Add a member state/ }))
        .getAllByRole("option")
        .map((option) => option.textContent),
    ).toEqual(["- Select -", "Texas"]);
    await expectNoAxeViolations(container);
  });

  it("saves the fee the Commission enters, and says it is saved", async () => {
    const fetchSpy = routeFetch({
      "GET /api/me": COMMISSION_ADMIN_RESPONSE,
      "GET /api/commission/settings": successResponse(makeCompactSettings()),
      "PUT /api/commission/fee": successResponse(
        makeCompactSettings({ compact_fee_cents: 0 }),
      ),
    });
    renderSignedIn(<Page />);
    const fee = await screen.findByRole("textbox", {
      name: /^PA Compact fee per Compact/,
    });

    await userEvent.clear(fee);
    await userEvent.type(fee, "0");
    await userEvent.click(screen.getByRole("button", { name: "Save fee" }));

    expect(
      await screen.findByText("The PA Compact fee is saved."),
    ).toBeVisible();
    expect(fee).toHaveValue("0.00");
    expect(
      await requestBodiesSentTo(fetchSpy, "PUT /api/commission/fee"),
    ).toEqual([{ amount_cents: 0 }]);
  });

  it("asks for a fee in dollars, in the list of things to fix and beside the field, when the fee entered is not a number", async () => {
    routeFetch({
      "GET /api/me": COMMISSION_ADMIN_RESPONSE,
      "GET /api/commission/settings": successResponse(makeCompactSettings()),
    });
    renderSignedIn(<Page />);
    const fee = await screen.findByRole("textbox", {
      name: /^PA Compact fee per Compact/,
    });

    await userEvent.clear(fee);
    await userEvent.type(fee, "ten");
    await userEvent.click(screen.getByRole("button", { name: "Save fee" }));

    expect(await errorSummaryLinks("Fix these to save:")).toEqual([
      "Enter the fee in dollars, up to 100000.00, such as 100.00.",
    ]);
    expect(fee).toHaveAccessibleDescription(
      "Paid by the PA, with the state's fee, for every Compact Privilege. Enter the fee in dollars, up to 100000.00, such as 100.00.",
    );
  });

  it("says the fee couldn't be saved when the API refuses it", async () => {
    routeFetch({
      "GET /api/me": COMMISSION_ADMIN_RESPONSE,
      "GET /api/commission/settings": successResponse(makeCompactSettings()),
      "PUT /api/commission/fee": errorResponse("VALIDATION_ERROR", 422),
    });
    renderSignedIn(<Page />);

    await userEvent.click(
      await screen.findByRole("button", { name: "Save fee" }),
    );

    expect(
      await screen.findByText(
        "Your changes couldn't be saved. Check them and try again.",
      ),
    ).toBeVisible();
  });

  it("says Nebraska is live, and no longer offers to make it live, once the Commission confirms in the dialog", async () => {
    const settingsWithNebraskaLive = makeCompactSettings({
      states: [
        KANSAS_STATUS,
        { ...NEBRASKA_STATUS, is_live: true },
        OKLAHOMA_STATUS,
        TEXAS_STATUS,
      ],
    });
    routeFetch({
      "GET /api/me": COMMISSION_ADMIN_RESPONSE,
      "GET /api/commission/settings": [
        successResponse(makeCompactSettings()),
        successResponse(settingsWithNebraskaLive),
      ],
      "POST /api/commission/states/NE/go-live":
        successResponse(makeStateSettings()),
    });
    renderSignedIn(<Page />);

    await userEvent.click(
      await screen.findByRole("button", { name: "Make Nebraska live" }),
    );
    await userEvent.click(
      within(screen.getByRole("dialog")).getByRole("button", {
        name: "Make Nebraska live",
      }),
    );

    expect(await screen.findByText("Nebraska is live.")).toBeVisible();
    expect(
      screen.queryByRole("button", { name: "Make Nebraska live" }),
    ).toBeNull();
  });

  it("says a state is live even when the list can't be refreshed after it", async () => {
    routeFetch({
      "GET /api/me": COMMISSION_ADMIN_RESPONSE,
      "GET /api/commission/settings": [
        successResponse(makeCompactSettings()),
        errorResponse("INTERNAL_ERROR", 500),
      ],
      "POST /api/commission/states/NE/go-live":
        successResponse(makeStateSettings()),
    });
    renderSignedIn(<Page />);

    await userEvent.click(
      await screen.findByRole("button", { name: "Make Nebraska live" }),
    );
    await userEvent.click(
      within(screen.getByRole("dialog")).getByRole("button", {
        name: "Make Nebraska live",
      }),
    );

    expect(
      await screen.findByText(
        "Nebraska is live, but the list couldn't be refreshed. Refresh the page to see it.",
      ),
    ).toBeVisible();
    expect(
      screen.queryByText(
        "Your changes couldn't be saved. Check them and try again.",
      ),
    ).toBeNull();
  });

  it("sends the fee once when Save fee is pressed twice before the first save ends", async () => {
    let finishSave: (response: Response) => void = () => {};
    const fetchSpy = routeFetch({
      "GET /api/me": COMMISSION_ADMIN_RESPONSE,
      "GET /api/commission/settings": successResponse(makeCompactSettings()),
    });
    // The save is held open until the test ends it; every other call is answered as routed above.
    const routedFetch = fetchSpy.getMockImplementation();
    fetchSpy.mockImplementation(async (input, init) => {
      if ((input as Request).method === "PUT") {
        return new Promise<Response>((resolve) => {
          finishSave = resolve;
        });
      }
      return routedFetch!(input, init);
    });
    renderSignedIn(<Page />);
    const saveFee = await screen.findByRole("button", { name: "Save fee" });

    await userEvent.click(saveFee);
    await userEvent.click(saveFee);

    expect(
      await requestBodiesSentTo(fetchSpy, "PUT /api/commission/fee"),
    ).toEqual([{ amount_cents: 1000 }]);
    expect(saveFee).toBeDisabled();
    finishSave(successResponse(makeCompactSettings()));
    expect(
      await screen.findByText("The PA Compact fee is saved."),
    ).toBeVisible();
    expect(saveFee).toBeEnabled();
  });

  it("says the change couldn't be saved when the API refuses to make the state live", async () => {
    routeFetch({
      "GET /api/me": COMMISSION_ADMIN_RESPONSE,
      "GET /api/commission/settings": successResponse(makeCompactSettings()),
      "POST /api/commission/states/NE/go-live":
        errorResponse("INVALID_TRANSITION"),
    });
    renderSignedIn(<Page />);

    await userEvent.click(
      await screen.findByRole("button", { name: "Make Nebraska live" }),
    );
    await userEvent.click(
      within(screen.getByRole("dialog")).getByRole("button", {
        name: "Make Nebraska live",
      }),
    );

    expect(
      await screen.findByText(
        "Your changes couldn't be saved. Check them and try again.",
      ),
    ).toBeVisible();
  });

  it("asks for a state, and opens no page, when Add is pressed with no state chosen", async () => {
    routeFetch({
      "GET /api/me": COMMISSION_ADMIN_RESPONSE,
      "GET /api/commission/settings": successResponse(makeCompactSettings()),
    });
    renderSignedIn(<Page />);

    await userEvent.click(await screen.findByRole("button", { name: "Add" }));

    // The message shows twice: in the list of things to fix, and beside the field.
    expect(screen.getAllByText("Choose a state to add.")[0]).toBeVisible();
    expect(mockPush).not.toHaveBeenCalled();
  });

  it("opens Texas's settings when Add is pressed with Texas, which isn't a member yet, chosen", async () => {
    routeFetch({
      "GET /api/me": COMMISSION_ADMIN_RESPONSE,
      "GET /api/commission/settings": successResponse(makeCompactSettings()),
    });
    renderSignedIn(<Page />);

    await userEvent.selectOptions(
      await screen.findByRole("combobox", { name: /Add a member state/ }),
      "TX",
    );
    await userEvent.click(screen.getByRole("button", { name: "Add" }));

    expect(mockPush).toHaveBeenCalledWith("/settings/state?code=TX");
  });

  it("says the settings couldn't be loaded when the API fails", async () => {
    routeFetch({
      "GET /api/me": COMMISSION_ADMIN_RESPONSE,
      "GET /api/commission/settings": errorResponse("INTERNAL_ERROR", 500),
    });
    renderSignedIn(<Page />);

    expect(
      await screen.findByText(
        "The settings couldn't be loaded. Refresh the page to try again.",
      ),
    ).toBeVisible();
  });
});

describe("a state administrator's settings", () => {
  it("saves only the state's own settings when its administrator presses Save changes", async () => {
    const fetchSpy = routeFetch({
      "GET /api/me": KANSAS_ADMIN_RESPONSE,
      "GET /api/states/KS/settings": successResponse(makeStateSettings()),
      "PUT /api/states/KS/settings": successResponse(makeStateSettings()),
    });
    const { container } = renderSignedIn(<Page />);

    await userEvent.click(
      await screen.findByRole("button", { name: "Save changes" }),
    );

    expect(await screen.findByText("Your changes are saved.")).toBeVisible();
    // Nothing about whether the state is a member, is live, or can be a state of qualifying
    // license, which only the Commission sets.
    expect(
      await requestBodiesSentTo(fetchSpy, "PUT /api/states/KS/settings"),
    ).toEqual([
      {
        privilege_fee_cents: 10000,
        jurisprudence_requirement: "attestation",
        supervision_agreement_requirement: "none",
        prescriptive_authority_requirement: "none",
        other_compliance_requirement: "none",
        practice_requirements_url: "https://ks.example/pa-practice",
        applications_emails: ["licensing@ks.example"],
        privileges_emails: ["privileges@ks.example"],
        discipline_emails: ["enforcement@ks.example"],
        administrator: {
          name: "Kai Kansas",
          email: "kai@ks.example",
          phone: "555-0100",
        },
      },
    ]);
    await expectNoAxeViolations(container);
  });

  it("says the settings couldn't be loaded when the API refuses the state's administrator", async () => {
    routeFetch({
      "GET /api/me": KANSAS_ADMIN_RESPONSE,
      "GET /api/states/KS/settings": errorResponse("FORBIDDEN", 403),
    });
    renderSignedIn(<Page />);

    expect(
      await screen.findByText(
        "The settings couldn't be loaded. Refresh the page to try again.",
      ),
    ).toBeVisible();
  });

  it("tells state staff without the admin permission that they can't change settings", async () => {
    routeFetch({
      "GET /api/me": currentUserResponseForStaff("KS", ["read_general"]),
    });
    renderSignedIn(<Page />);

    expect(
      await screen.findByText(
        "Only a state's administrator or the Commission can change settings.",
      ),
    ).toBeVisible();
  });

  it("shows nothing when the API fails to say who is signed in", async () => {
    routeFetch({ "GET /api/me": errorResponse("INTERNAL_ERROR", 500) });
    const { container } = renderSignedIn(<Page />);

    await waitFor(() => expect(container).toBeEmptyDOMElement());
  });
});
