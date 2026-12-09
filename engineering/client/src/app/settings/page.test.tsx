import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { CognitoUserSession } from "amazon-cognito-identity-js";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import { useAuth } from "src/contexts/AuthContext";
import { CurrentUserProvider } from "src/contexts/CurrentUserContext";
import { getCurrentSession } from "src/lib/auth";
import {
  errorResponse,
  errorSummaryLinks,
  successResponse,
} from "src/tests/application";
import { expectNoAxeViolations } from "src/tests/axe";
import { routeFetch } from "src/tests/fetch";
import { compactSettings, standing, stateSettings } from "src/tests/settings";
import Page from "./page";

vi.mock("src/lib/auth");
vi.mock("src/contexts/AuthContext");
const push = vi.fn();
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace: vi.fn() }),
}));

// The modal's focus trap counts an element as visible only if it has layout, which jsdom never gives.
beforeAll(() => {
  vi.spyOn(Element.prototype, "getClientRects").mockReturnValue([
    {},
  ] as unknown as DOMRectList);
});

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(useAuth).mockReturnValue({
    isLoading: false,
    idToken: "valid-token",
    email: "staff@example.org",
    signOut: vi.fn(),
    signIn: vi.fn(),
    completeNewPassword: vi.fn(),
    verifyTotpSetup: vi.fn(),
    answerTotp: vi.fn(),
  });
  vi.mocked(getCurrentSession).mockResolvedValue({
    getIdToken: () => ({ getJwtToken: () => "valid-token" }),
  } as CognitoUserSession);
});

function me(role: string, state: string | null, permissions: string[]) {
  return successResponse({
    user_id: "8f14e45f-ceea-467f-a0e6-2b5c3d1a9e2b",
    email: "staff@example.org",
    given_name: "Avery",
    family_name: "Sample",
    role,
    state_code: state,
    is_active: true,
    permissions,
  });
}

const COMMISSION = me("compact_admin", null, ["read_general", "compact_admin"]);
const KANSAS_ADMIN = me("state_admin", "KS", ["read_general", "admin"]);

function renderPage() {
  return render(
    <CurrentUserProvider>
      <Page />
    </CurrentUserProvider>,
  );
}

describe("the Commission's settings", () => {
  it("shows the Commission's fee and every member state", async () => {
    routeFetch({
      "GET /api/me": COMMISSION,
      "GET /api/commission/settings": successResponse(compactSettings()),
    });
    const { container } = renderPage();

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "PA Compact settings",
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("textbox", { name: /^PA Compact fee per Compact/ }),
    ).toHaveValue("10.00");
    const table = screen.getByRole("table");
    expect(within(table).getByText("Kansas")).toBeInTheDocument();
    expect(within(table).queryByText("Texas")).toBeNull();
    expect(
      within(screen.getByRole("combobox", { name: /Add a member state/ }))
        .getAllByRole("option")
        .map((option) => option.textContent),
    ).toEqual(["- Select -", "Texas"]);
    await expectNoAxeViolations(container);
  });

  it("saves the Commission's fee", async () => {
    const spy = routeFetch({
      "GET /api/me": COMMISSION,
      "GET /api/commission/settings": successResponse(compactSettings()),
      "PUT /api/commission/fee": successResponse(
        compactSettings({ compact_fee_cents: 0 }),
      ),
    });
    renderPage();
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
    const [sent] = spy.mock.calls
      .map(([input]) => input as Request)
      .filter((r) => r.method === "PUT");
    expect(await sent.json()).toEqual({ amount_cents: 0 });
  });

  it("asks for a fee in dollars", async () => {
    routeFetch({
      "GET /api/me": COMMISSION,
      "GET /api/commission/settings": successResponse(compactSettings()),
    });
    renderPage();
    const fee = await screen.findByRole("textbox", {
      name: /^PA Compact fee per Compact/,
    });

    await userEvent.clear(fee);
    await userEvent.type(fee, "ten");
    await userEvent.click(screen.getByRole("button", { name: "Save fee" }));

    expect(await errorSummaryLinks("Fix these to save:")).toEqual([
      "Enter the fee in dollars, up to 100000.00, such as 100.00.",
    ]);
  });

  it("says when the fee couldn't be saved", async () => {
    routeFetch({
      "GET /api/me": COMMISSION,
      "GET /api/commission/settings": successResponse(compactSettings()),
      "PUT /api/commission/fee": errorResponse("VALIDATION_ERROR", 422),
    });
    renderPage();

    await userEvent.click(
      await screen.findByRole("button", { name: "Save fee" }),
    );

    expect(
      await screen.findByText(
        "Your changes couldn't be saved. Check them and try again.",
      ),
    ).toBeVisible();
  });

  it("makes a state live once the Commission confirms", async () => {
    const live = compactSettings();
    live.states[1] = standing({ code: "NE", name: "Nebraska" });
    routeFetch({
      "GET /api/me": COMMISSION,
      "GET /api/commission/settings": [
        successResponse(compactSettings()),
        successResponse(live),
      ],
      "POST /api/commission/states/NE/go-live":
        successResponse(stateSettings()),
    });
    renderPage();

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
      "GET /api/me": COMMISSION,
      "GET /api/commission/settings": [
        successResponse(compactSettings()),
        errorResponse("INTERNAL_ERROR", 500),
      ],
      "POST /api/commission/states/NE/go-live":
        successResponse(stateSettings()),
    });
    renderPage();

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

  it("sends the fee once while it saves", async () => {
    let finishSave: (response: Response) => void = () => {};
    const spy = routeFetch({
      "GET /api/me": COMMISSION,
      "GET /api/commission/settings": successResponse(compactSettings()),
      "PUT /api/commission/fee": () => successResponse(compactSettings()),
    });
    const answer = spy.getMockImplementation();
    spy.mockImplementation(async (input, init) => {
      if ((input as Request).method === "PUT") {
        return new Promise<Response>((resolve) => {
          finishSave = resolve;
        });
      }
      return answer!(input, init);
    });
    renderPage();
    const saveFee = await screen.findByRole("button", { name: "Save fee" });

    await userEvent.click(saveFee);
    await userEvent.click(saveFee);

    const puts = spy.mock.calls.filter(
      ([input]) => (input as Request).method === "PUT",
    );
    expect(puts).toHaveLength(1);
    expect(saveFee).toBeDisabled();
    finishSave(successResponse(compactSettings()));
    expect(
      await screen.findByText("The PA Compact fee is saved."),
    ).toBeVisible();
    expect(saveFee).toBeEnabled();
  });

  it("says when a state couldn't be made live", async () => {
    routeFetch({
      "GET /api/me": COMMISSION,
      "GET /api/commission/settings": successResponse(compactSettings()),
      "POST /api/commission/states/NE/go-live":
        errorResponse("INVALID_TRANSITION"),
    });
    renderPage();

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

  it("opens a state that isn't a member yet to add it", async () => {
    routeFetch({
      "GET /api/me": COMMISSION,
      "GET /api/commission/settings": successResponse(compactSettings()),
    });
    renderPage();
    const add = await screen.findByRole("button", { name: "Add" });

    await userEvent.click(add);
    expect(push).not.toHaveBeenCalled();
    expect(screen.getAllByText("Choose a state to add.")[0]).toBeVisible();
    await userEvent.selectOptions(
      screen.getByRole("combobox", { name: /Add a member state/ }),
      "TX",
    );
    await userEvent.click(add);

    expect(push).toHaveBeenCalledWith("/settings/state?code=TX");
  });

  it("says when the settings couldn't be loaded", async () => {
    routeFetch({
      "GET /api/me": COMMISSION,
      "GET /api/commission/settings": errorResponse("INTERNAL_ERROR", 500),
    });
    renderPage();

    expect(
      await screen.findByText(
        "The settings couldn't be loaded. Refresh the page to try again.",
      ),
    ).toBeVisible();
  });
});

describe("a state administrator's settings", () => {
  it("shows and saves the administrator's own state", async () => {
    const spy = routeFetch({
      "GET /api/me": KANSAS_ADMIN,
      "GET /api/states/KS/settings": successResponse(stateSettings()),
      "PUT /api/states/KS/settings": successResponse(stateSettings()),
    });
    const { container } = renderPage();

    await userEvent.click(
      await screen.findByRole("button", { name: "Save changes" }),
    );

    expect(await screen.findByText("Your changes are saved.")).toBeVisible();
    const [sent] = spy.mock.calls
      .map(([input]) => input as Request)
      .filter((r) => r.method === "PUT");
    // Only the state's own settings: nothing about its standing, which only the Commission sets.
    expect(Object.keys(await sent.json()).sort()).toEqual([
      "administrator",
      "applications_emails",
      "discipline_emails",
      "jurisprudence_requirement",
      "other_compliance_requirement",
      "practice_requirements_url",
      "prescriptive_authority_requirement",
      "privilege_fee_cents",
      "privileges_emails",
      "supervision_agreement_requirement",
    ]);
    await expectNoAxeViolations(container);
  });

  it("says when the state's settings couldn't be loaded", async () => {
    routeFetch({
      "GET /api/me": KANSAS_ADMIN,
      "GET /api/states/KS/settings": errorResponse("FORBIDDEN", 403),
    });
    renderPage();

    expect(
      await screen.findByText(
        "The settings couldn't be loaded. Refresh the page to try again.",
      ),
    ).toBeVisible();
  });

  it("tells state staff without the admin permission that they can't change settings", async () => {
    routeFetch({ "GET /api/me": me("state_staff", "KS", ["read_general"]) });
    renderPage();

    expect(
      await screen.findByText(
        "Only a state's administrator or the Commission can change settings.",
      ),
    ).toBeVisible();
  });

  it("shows nothing when it can't tell who is signed in", async () => {
    routeFetch({ "GET /api/me": errorResponse("INTERNAL_ERROR", 500) });
    const { container } = renderPage();

    await waitFor(() => expect(container).toBeEmptyDOMElement());
  });
});
