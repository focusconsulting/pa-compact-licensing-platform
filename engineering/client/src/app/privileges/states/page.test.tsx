import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  readPrivilegeSelection,
  storePrivilegeSelection,
} from "src/lib/privileges";
import {
  errorResponse,
  errorSummaryLinks,
  successResponse,
} from "src/tests/application";
import { expectNoAxeViolations } from "src/tests/axe";
import { routeFetch } from "src/tests/fetch";
import {
  letAnsweredRequestsFinish,
  makePendingResponse,
} from "src/tests/pendingResponse";
import {
  MISSOURI_PROOF,
  PRIVILEGE_STATES,
  makePrivilegeOptions,
} from "src/tests/privilegeData";
import { signInAsPa } from "src/tests/signIn";
import Page from "./page";

vi.mock("src/lib/auth");
vi.mock("src/contexts/AuthContext");
const routerPush = vi.fn();
const routerReplace = vi.fn();
// The same object each render, as Next.js gives, so the page loads once. A test that needs the
// page to load a second time replaces it.
let router = { push: routerPush, replace: routerReplace };
vi.mock("next/navigation", () => ({ useRouter: () => router }));

const OPTIONS_ROUTE = "GET /api/me/privilege-requests/options";

beforeEach(() => {
  vi.clearAllMocks();
  sessionStorage.clear();
  signInAsPa();
});

/**
 * Answers the page's requests: the options `makePrivilegeOptions` makes and every state the
 * fixtures name, unless `overrides` gives another answer for a route.
 */
function routeStatesPageRequests(
  overrides: Parameters<typeof routeFetch>[0] = {},
) {
  return routeFetch({
    [OPTIONS_ROUTE]: successResponse(makePrivilegeOptions()),
    "GET /api/public/states": successResponse(PRIVILEGE_STATES),
    ...overrides,
  });
}

/** Shows the page and waits until it has loaded. */
async function renderLoadedStatesPage() {
  const view = render(<Page />);
  await screen.findByRole("heading", { level: 1, name: "Choose states" });
  return view;
}

/** The box beside the list that shows the states the PA has ticked, with their fees. */
const getSelectedStatesBox = () =>
  screen.getByRole("region", { name: /Selected states/ });

const pressContinue = () =>
  userEvent.click(screen.getByRole("button", { name: "Continue" }));

describe("the Choose states page", () => {
  it("lists Missouri, Nebraska and Oklahoma to tick when those are the states the PA can choose", async () => {
    routeStatesPageRequests({
      [OPTIONS_ROUTE]: successResponse(makePrivilegeOptions()),
    });
    const { container } = await renderLoadedStatesPage();

    expect(
      screen.getAllByRole("checkbox").map((box) => box.getAttribute("id")),
    ).toEqual(["state-MO", "state-NE", "state-OK"]);
    await expectNoAxeViolations(container);
  });

  it("says Kansas isn't listed when Kansas is the PA's state of qualifying license", async () => {
    routeStatesPageRequests({
      [OPTIONS_ROUTE]: successResponse(
        makePrivilegeOptions({ qualifying_license_state_code: "KS" }),
      ),
    });
    await renderLoadedStatesPage();

    expect(
      screen.getByText(
        "These are the states where you can apply for a Compact Privilege. Kansas isn't on the list because it already serves as your State of Qualifying License.",
      ),
    ).toBeInTheDocument();
  });

  it("says Texas is not open for applications yet when the API lists it as not open", async () => {
    routeStatesPageRequests({
      [OPTIONS_ROUTE]: successResponse(
        makePrivilegeOptions({ not_open: ["TX"] }),
      ),
    });
    await renderLoadedStatesPage();

    expect(
      screen.getByText("Not open for applications yet: Texas."),
    ).toBeInTheDocument();
  });

  it("leaves out the line about states not open yet when every state is open", async () => {
    routeStatesPageRequests({
      [OPTIONS_ROUTE]: successResponse(makePrivilegeOptions({ not_open: [] })),
    });
    await renderLoadedStatesPage();

    expect(screen.queryByText(/Not open for applications/)).toBeNull();
  });

  it("lists Colorado apart from the states to tick when the PA already applied there", async () => {
    routeStatesPageRequests({
      [OPTIONS_ROUTE]: successResponse(
        makePrivilegeOptions({ held_or_applied_to: ["CO"] }),
      ),
    });
    await renderLoadedStatesPage();

    await userEvent.click(
      screen.getByRole("button", {
        name: "States where you have a Compact Privilege or an application (1)",
      }),
    );

    expect(screen.getByText("Colorado")).toBeVisible();
  });

  it("leaves out the list of states the PA holds a privilege in or applied to when there are none", async () => {
    routeStatesPageRequests({
      [OPTIONS_ROUTE]: successResponse(
        makePrivilegeOptions({ held_or_applied_to: [] }),
      ),
    });
    await renderLoadedStatesPage();

    expect(
      screen.queryByRole("button", { name: /States where you have/ }),
    ).toBeNull();
  });

  it("shows Missouri and Oklahoma as the two selected states when the PA ticks three states and unticks Nebraska", async () => {
    routeStatesPageRequests();
    await renderLoadedStatesPage();

    await userEvent.click(screen.getByLabelText("Oklahoma"));
    await userEvent.click(screen.getByLabelText("Missouri"));
    await userEvent.click(screen.getByLabelText("Nebraska"));
    await userEvent.click(screen.getByLabelText("Nebraska"));

    const selectedStatesBox = within(getSelectedStatesBox());
    expect(
      selectedStatesBox.getByRole("heading", { name: "Selected states (2)" }),
    ).toBeInTheDocument();
    expect(
      selectedStatesBox
        .getAllByRole("heading", { level: 3 })
        .map((stateHeading) => stateHeading.textContent),
    ).toEqual(["Missouri", "Oklahoma"]);
  });

  it("says Oklahoma has a jurisprudence requirement when the PA ticks Oklahoma, which asks for the attestation", async () => {
    routeStatesPageRequests();
    await renderLoadedStatesPage();

    await userEvent.click(screen.getByLabelText("Oklahoma"));

    expect(
      within(getSelectedStatesBox()).getByText(
        "Has a jurisprudence requirement.",
      ),
    ).toBeInTheDocument();
  });

  it("asks for a file proving Missouri's jurisprudence requirement when the PA ticks Missouri, which asks for an upload", async () => {
    routeStatesPageRequests();
    await renderLoadedStatesPage();

    await userEvent.click(screen.getByLabelText("Missouri"));

    expect(
      within(getSelectedStatesBox()).getByLabelText(
        /Proof you met Missouri's jurisprudence requirement/,
      ),
    ).toBeInTheDocument();
  });

  it("totals $245.00 when the PA ticks Missouri and Oklahoma", async () => {
    routeStatesPageRequests();
    await renderLoadedStatesPage();

    await userEvent.click(screen.getByLabelText("Missouri"));
    await userEvent.click(screen.getByLabelText("Oklahoma"));

    // Missouri's $125 fee and Oklahoma's $100 fee, plus the $10 administrative fee for each.
    expect(
      within(getSelectedStatesBox()).getByText("$245.00"),
    ).toBeInTheDocument();
  });

  it("asks for at least one state, and stays on the page, when the PA continues with none ticked", async () => {
    routeStatesPageRequests();
    await renderLoadedStatesPage();

    await pressContinue();

    expect(await errorSummaryLinks("Fix these before you continue")).toEqual([
      "Choose at least one state",
    ]);
    expect(routerPush).not.toHaveBeenCalled();
  });

  it("links the request for a state to the list's heading when the PA has no state left to tick", async () => {
    routeStatesPageRequests({
      [OPTIONS_ROUTE]: successResponse(makePrivilegeOptions({ states: [] })),
    });
    await renderLoadedStatesPage();

    await pressContinue();

    expect(await errorSummaryLinks("Fix these before you continue")).toEqual([
      "Choose at least one state",
    ]);
    expect(
      screen.getByRole("link", { name: "Choose at least one state" }),
    ).toHaveAttribute("href", "#states-heading");
  });

  it("asks the PA to choose 1 state when they tick two and one application takes at most 1", async () => {
    routeStatesPageRequests({
      [OPTIONS_ROUTE]: successResponse(makePrivilegeOptions({ max_states: 1 })),
    });
    await renderLoadedStatesPage();

    await userEvent.click(screen.getByLabelText("Oklahoma"));
    await userEvent.click(screen.getByLabelText("Nebraska"));
    await pressContinue();

    expect(await errorSummaryLinks("Fix these before you continue")).toEqual([
      "Choose 1 state",
    ]);
  });

  it("asks for Missouri's proof when the PA ticks Missouri and continues without uploading it", async () => {
    routeStatesPageRequests();
    await renderLoadedStatesPage();

    await userEvent.click(screen.getByLabelText("Missouri"));
    await pressContinue();

    expect(await errorSummaryLinks("Fix these before you continue")).toEqual([
      "Upload proof you met Missouri's jurisprudence requirement",
    ]);
  });

  it("stores Oklahoma as the PA's choice, for the next page, when the PA ticks it and continues", async () => {
    routeStatesPageRequests();
    await renderLoadedStatesPage();

    await userEvent.click(screen.getByLabelText("Oklahoma"));
    await pressContinue();

    expect(readPrivilegeSelection()).toEqual({
      stateCodes: ["OK"],
      proofs: {},
    });
  });

  it("goes to the attestations page when the PA ticks Oklahoma and continues", async () => {
    routeStatesPageRequests();
    await renderLoadedStatesPage();

    await userEvent.click(screen.getByLabelText("Oklahoma"));
    await pressContinue();

    expect(routerPush).toHaveBeenCalledWith("/privileges/attestations");
  });

  it("ticks Missouri and leaves out Colorado when the PA chose both earlier and can no longer choose Colorado", async () => {
    storePrivilegeSelection({
      stateCodes: ["MO", "CO"],
      proofs: { MO: MISSOURI_PROOF },
    });
    // Colorado is not among the states to choose: the PA has applied there since.
    routeStatesPageRequests({
      [OPTIONS_ROUTE]: successResponse(
        makePrivilegeOptions({ held_or_applied_to: ["CO"] }),
      ),
    });
    await renderLoadedStatesPage();

    expect(screen.getByLabelText("Missouri")).toBeChecked();
    expect(
      within(getSelectedStatesBox()).getByRole("heading", {
        name: "Selected states (1)",
      }),
    ).toBeInTheDocument();
  });

  it("keeps the proof the PA uploaded for Missouri earlier when they come back and continue", async () => {
    storePrivilegeSelection({
      stateCodes: ["MO"],
      proofs: { MO: MISSOURI_PROOF },
    });
    routeStatesPageRequests();
    await renderLoadedStatesPage();

    await pressContinue();

    expect(readPrivilegeSelection()).toEqual({
      stateCodes: ["MO"],
      proofs: { MO: MISSOURI_PROOF },
    });
  });

  it("sends the PA to the dashboard when the API answers that they are not eligible for Compact Privileges", async () => {
    routeStatesPageRequests({
      [OPTIONS_ROUTE]: errorResponse("NOT_ELIGIBLE_FOR_PRIVILEGES"),
    });
    render(<Page />);

    await waitFor(() =>
      expect(routerReplace).toHaveBeenCalledWith("/dashboard"),
    );
  });

  it("says the page couldn't be loaded when the API's list of states lacks a state the PA's options name", async () => {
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

  // The page drops the answer to a load once it has started another, or has been left. A page
  // that has been left shows nothing either way, so these tests make the page load twice, by
  // giving it a new router, and answer the first load last.
  it.each([
    [
      "is answered with every state open",
      successResponse(makePrivilegeOptions({ not_open: [] })),
    ],
    ["fails", errorResponse("INTERNAL_ERROR", 500)],
  ])(
    "keeps showing the second load's line that Texas is not open, with no error, when the first load %s after it",
    async (_howTheFirstLoadEnds, firstLoadAnswer) => {
      const firstLoad = makePendingResponse();
      routeStatesPageRequests({
        [OPTIONS_ROUTE]: [
          firstLoad.waitForAnswer,
          successResponse(makePrivilegeOptions({ not_open: ["TX"] })),
        ],
      });
      const { rerender } = render(<Page />);
      router = { push: routerPush, replace: routerReplace };
      rerender(<Page />);
      await screen.findByText("Not open for applications yet: Texas.");

      firstLoad.answerWith(firstLoadAnswer);
      await letAnsweredRequestsFinish();

      expect(
        screen.getByText("Not open for applications yet: Texas."),
      ).toBeInTheDocument();
      expect(
        screen.queryByText(
          "We couldn't load your application. Try again later.",
        ),
      ).toBeNull();
    },
  );
});
