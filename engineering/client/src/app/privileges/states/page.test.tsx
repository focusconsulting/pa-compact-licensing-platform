import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  errorResponse,
  errorSummaryLinks,
  successResponse,
} from "src/tests/application";
import { expectNoAxeViolations } from "src/tests/axe";
import { routeFetch } from "src/tests/fetch";
import { PRIVILEGE_STATES, makeOptions } from "src/tests/privilegeData";
import { signInPa } from "src/tests/signedInPa";
import Page from "./page";

vi.mock("src/lib/auth");
vi.mock("src/contexts/AuthContext");
const push = vi.fn();
const replace = vi.fn();
// The same object each render, as Next.js gives, so effects that depend on the router run once.
const router = { push, replace };
vi.mock("next/navigation", () => ({ useRouter: () => router }));

const PROOF = {
  id: "7a1c9e2b-0d3f-4e5a-8b6c-1f2e3d4c5b6a",
  fileName: "mo.pdf",
};

beforeEach(() => {
  vi.clearAllMocks();
  sessionStorage.clear();
  signInPa();
});

/** Answers the page's requests with the default options, unless `overrides` says otherwise. */
function routeStatesPageRequests(overrides: Record<string, Response> = {}) {
  return routeFetch({
    "GET /api/me/privilege-requests/options": successResponse(makeOptions()),
    "GET /api/public/states": successResponse(PRIVILEGE_STATES),
    ...overrides,
  });
}

const selectedStates = () =>
  screen.getByRole("region", { name: /Selected states/ });

const savedSelection = () =>
  JSON.parse(sessionStorage.getItem("privilegeSelection") ?? "null");

describe("the choose states page", () => {
  it("lists the states the PA can choose, and says why the others are not listed", async () => {
    routeStatesPageRequests();
    const { container } = render(<Page />);

    expect(
      await screen.findByRole("heading", { level: 1, name: "Choose states" }),
    ).toBeInTheDocument();
    expect(
      screen.getAllByRole("checkbox").map((box) => box.getAttribute("id")),
    ).toEqual(["state-MO", "state-NE", "state-OK"]);
    expect(
      screen.getByText(
        "These are the states where you can apply for a Compact Privilege. Kansas isn't on the list because it already serves as your State of Qualifying License.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Not open for applications yet: Texas."),
    ).toBeInTheDocument();
    await userEvent.click(
      screen.getByRole("button", {
        name: "States where you have a Compact Privilege or an application (1)",
      }),
    );
    expect(screen.getByText("Colorado")).toBeVisible();
    await expectNoAxeViolations(container);
  });

  it("leaves out the not open line and the held states when there are none", async () => {
    routeStatesPageRequests({
      "GET /api/me/privilege-requests/options": successResponse(
        makeOptions({ held_or_applied_to: [], not_open: [] }),
      ),
    });
    render(<Page />);

    await screen.findByRole("heading", { level: 1, name: "Choose states" });
    expect(screen.queryByText(/Not open for applications/)).toBeNull();
    expect(
      screen.queryByRole("button", { name: /States where you have/ }),
    ).toBeNull();
  });

  it("shows each chosen state's fees and requirement beside the list, and the total", async () => {
    routeStatesPageRequests();
    render(<Page />);

    await userEvent.click(await screen.findByLabelText("Oklahoma"));
    await userEvent.click(screen.getByLabelText("Missouri"));
    await userEvent.click(screen.getByLabelText("Nebraska"));
    await userEvent.click(screen.getByLabelText("Nebraska"));

    const box = within(selectedStates());
    expect(
      box.getByRole("heading", { name: "Selected states (2)" }),
    ).toBeInTheDocument();
    expect(
      box.getAllByRole("heading", { level: 3 }).map((h) => h.textContent),
    ).toEqual(["Missouri", "Oklahoma"]);
    expect(
      box.getByText("Has a jurisprudence requirement."),
    ).toBeInTheDocument();
    expect(
      box.getByLabelText(/Proof you met Missouri's jurisprudence requirement/),
    ).toBeInTheDocument();
    expect(box.getByText("$245.00")).toBeInTheDocument();
  });

  it("asks for a state when the PA continues with none chosen", async () => {
    routeStatesPageRequests();
    render(<Page />);

    await userEvent.click(
      await screen.findByRole("button", { name: "Continue" }),
    );

    expect(await errorSummaryLinks("Fix these before you continue")).toEqual([
      "Choose at least one state",
    ]);
    expect(push).not.toHaveBeenCalled();
  });

  it("asks for a state and links to the heading when the PA has no state left to choose", async () => {
    routeStatesPageRequests({
      "GET /api/me/privilege-requests/options": successResponse(
        makeOptions({ states: [] }),
      ),
    });
    render(<Page />);

    await userEvent.click(
      await screen.findByRole("button", { name: "Continue" }),
    );

    expect(await errorSummaryLinks("Fix these before you continue")).toEqual([
      "Choose at least one state",
    ]);
    expect(
      screen.getByRole("link", { name: "Choose at least one state" }),
    ).toHaveAttribute("href", "#states-heading");
  });

  it("asks the PA to choose fewer states than the most one application takes", async () => {
    routeStatesPageRequests({
      "GET /api/me/privilege-requests/options": successResponse(
        makeOptions({ max_states: 1 }),
      ),
    });
    render(<Page />);

    await userEvent.click(await screen.findByLabelText("Oklahoma"));
    await userEvent.click(screen.getByLabelText("Nebraska"));
    await userEvent.click(screen.getByRole("button", { name: "Continue" }));

    expect(await errorSummaryLinks("Fix these before you continue")).toEqual([
      "Choose 1 state",
    ]);
  });

  it("asks for the proof a chosen state asks for", async () => {
    routeStatesPageRequests();
    render(<Page />);

    await userEvent.click(await screen.findByLabelText("Missouri"));
    await userEvent.click(screen.getByRole("button", { name: "Continue" }));

    expect(await errorSummaryLinks("Fix these before you continue")).toEqual([
      "Upload proof you met Missouri's jurisprudence requirement",
    ]);
  });

  it("keeps the chosen states and goes to the attestations", async () => {
    routeStatesPageRequests();
    render(<Page />);

    await userEvent.click(await screen.findByLabelText("Oklahoma"));
    await userEvent.click(screen.getByRole("button", { name: "Continue" }));

    expect(savedSelection()).toEqual({ stateCodes: ["OK"], proofs: {} });
    expect(push).toHaveBeenCalledWith("/privileges/attestations");
  });

  it("shows what the PA chose before, leaving out a state they can no longer choose, and keeps its proof", async () => {
    sessionStorage.setItem(
      "privilegeSelection",
      JSON.stringify({ stateCodes: ["MO", "CO"], proofs: { MO: PROOF } }),
    );
    routeStatesPageRequests();
    render(<Page />);

    expect(await screen.findByLabelText("Missouri")).toBeChecked();
    expect(
      within(selectedStates()).getByRole("heading", {
        name: "Selected states (1)",
      }),
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Continue" }));

    expect(savedSelection()).toEqual({
      stateCodes: ["MO"],
      proofs: { MO: PROOF },
    });
  });

  it("sends a PA who cannot apply to the dashboard", async () => {
    routeStatesPageRequests({
      "GET /api/me/privilege-requests/options": errorResponse(
        "NOT_ELIGIBLE_FOR_PRIVILEGES",
      ),
    });
    render(<Page />);

    await waitFor(() => expect(replace).toHaveBeenCalledWith("/dashboard"));
  });

  it("says the page cannot be loaded when a state it names is not listed", async () => {
    routeStatesPageRequests({
      "GET /api/public/states": successResponse([]),
    });
    render(<Page />);

    expect(
      await screen.findByText(
        "We couldn't load your application. Try again later.",
      ),
    ).toBeInTheDocument();
  });

  // Protects against updating a page that is no longer on screen.
  it.each([
    ["loads", {}],
    [
      "fails",
      {
        "GET /api/me/privilege-requests/options": errorResponse(
          "INTERNAL_ERROR",
          500,
        ),
      },
    ],
  ])(
    "renders nothing when the options %s after the page is unmounted",
    async (_, overrides) => {
      routeStatesPageRequests(overrides);
      const { unmount, container } = render(<Page />);
      unmount();

      await new Promise((resolve) => {
        setTimeout(resolve, 0);
      });

      expect(container).toBeEmptyDOMElement();
    },
  );
});
