import { render, screen, waitFor } from "@testing-library/react";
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
import { requestBodiesSentTo, routeFetch } from "src/tests/fetch";
import {
  letAnsweredRequestsFinish,
  makePendingResponse,
} from "src/tests/pendingResponse";
import {
  MISSOURI_PROOF,
  PRIVILEGE_ATTESTATIONS,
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

const ATTESTATIONS_ROUTE = "GET /api/public/attestations";
const APPLY_ROUTE = "POST /api/me/privilege-requests";
const TWO_ATTESTATIONS_EVERY_STATE_ASKS_FOR = [
  { code: "patient_location_compliance", version: 1 },
  { code: "supervision_compliance", version: 2 },
];

beforeEach(() => {
  vi.clearAllMocks();
  sessionStorage.clear();
  signInAsPa();
});

/**
 * Stores the states the PA ticked on the Choose states page, and any proof uploaded there, as
 * that page does before it sends the PA here.
 */
function storeChosenStates(
  stateCodes: string[],
  proofs: Parameters<typeof storePrivilegeSelection>[0]["proofs"] = {},
) {
  storePrivilegeSelection({ stateCodes, proofs });
}

/**
 * Answers the page's requests: the options `makePrivilegeOptions` makes, the three current
 * attestations, and an application the API accepts, unless `overrides` gives another answer
 * for a route.
 */
function routeAttestationsPageRequests(
  overrides: Parameters<typeof routeFetch>[0] = {},
) {
  return routeFetch({
    "GET /api/me/privilege-requests/options": successResponse(
      makePrivilegeOptions(),
    ),
    [ATTESTATIONS_ROUTE]: successResponse(PRIVILEGE_ATTESTATIONS),
    [APPLY_ROUTE]: successResponse([], 201),
    ...overrides,
  });
}

/** Ticks every box on the page, types Jordan Alex Sample as the legal name, and presses Continue. */
async function tickEveryBoxTypeNameAndContinue() {
  const boxes = await screen.findAllByRole("checkbox");
  await boxes.reduce(
    (previous, box) => previous.then(() => userEvent.click(box)),
    Promise.resolve(),
  );
  await userEvent.type(
    screen.getByLabelText(/Type your full legal name/),
    "Jordan Alex Sample",
  );
  await userEvent.click(screen.getByRole("button", { name: "Continue" }));
}

describe("the attestations page of an application for Compact Privileges", () => {
  it("names Missouri and Oklahoma in its heading when the PA chose those two states", async () => {
    storeChosenStates(["OK", "MO"], { MO: MISSOURI_PROOF });
    routeAttestationsPageRequests();
    const { container } = render(<Page />);

    expect(
      await screen.findByRole("heading", {
        level: 2,
        name: "Attestations for Missouri and Oklahoma",
      }),
    ).toBeInTheDocument();
    await expectNoAxeViolations(container);
  });

  it("shows a box for each attestation every state asks for, and a jurisprudence box only for Oklahoma, when Missouri asks for an upload in its place", async () => {
    storeChosenStates(["OK", "MO"], { MO: MISSOURI_PROOF });
    routeAttestationsPageRequests();
    render(<Page />);

    expect(
      (await screen.findAllByRole("checkbox")).map((box) =>
        box.getAttribute("id"),
      ),
    ).toEqual([
      "attestation-patient_location_compliance",
      "attestation-supervision_compliance",
      "jurisprudence-OK",
    ]);
  });

  it("shows the jurisprudence attestation's wording, with a link to Oklahoma's practice requirements, when the PA chose Oklahoma", async () => {
    storeChosenStates(["OK"]);
    routeAttestationsPageRequests();
    render(<Page />);

    expect(
      await screen.findByText(
        "If a jurisprudence requirement exists, I will complete it.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Oklahoma's practice requirements" }),
    ).toHaveAttribute("href", "https://ok.example/pa-practice");
  });

  it("shows no jurisprudence confirmation when the PA chose only Nebraska, which has no jurisprudence requirement", async () => {
    storeChosenStates(["NE"]);
    routeAttestationsPageRequests();
    render(<Page />);

    await screen.findAllByRole("checkbox");
    expect(
      screen.queryByRole("heading", { name: "Jurisprudence confirmation" }),
    ).toBeNull();
  });

  it("asks for each attestation, Oklahoma's jurisprudence confirmation, and the legal name when the PA continues with nothing filled in", async () => {
    storeChosenStates(["OK"]);
    routeAttestationsPageRequests();
    render(<Page />);

    await userEvent.click(
      await screen.findByRole("button", { name: "Continue" }),
    );

    expect(await errorSummaryLinks("Fix these before you continue")).toEqual([
      "Check each attestation",
      "Confirm Oklahoma's jurisprudence requirement",
      "Type your full legal name",
    ]);
  });

  it("asks only for Oklahoma's jurisprudence confirmation and the legal name when the jurisprudence attestation is the only current one", async () => {
    storeChosenStates(["OK"]);
    routeAttestationsPageRequests({
      [ATTESTATIONS_ROUTE]: successResponse(
        PRIVILEGE_ATTESTATIONS.filter(
          (attestation) => attestation.code === "jurisprudence",
        ),
      ),
    });
    render(<Page />);

    await userEvent.click(
      await screen.findByRole("button", { name: "Continue" }),
    );

    expect(await errorSummaryLinks("Fix these before you continue")).toEqual([
      "Confirm Oklahoma's jurisprudence requirement",
      "Type your full legal name",
    ]);
  });

  it("sends the chosen states, the three attestations with their versions, the typed name, and Missouri's proof when the PA accepts everything for Missouri and Oklahoma", async () => {
    storeChosenStates(["OK", "MO"], { MO: MISSOURI_PROOF });
    const fetchSpy = routeAttestationsPageRequests();
    render(<Page />);

    await tickEveryBoxTypeNameAndContinue();

    await waitFor(() => expect(routerPush).toHaveBeenCalled());
    expect(await requestBodiesSentTo(fetchSpy, APPLY_ROUTE)).toEqual([
      {
        remote_state_codes: ["MO", "OK"],
        attestations: [
          ...TWO_ATTESTATIONS_EVERY_STATE_ASKS_FOR,
          { code: "jurisprudence", version: 1 },
        ],
        sworn: true,
        sworn_name: "Jordan Alex Sample",
        proof_document_ids: { MO: MISSOURI_PROOF.id },
      },
    ]);
  });

  it("goes to the review and pay page when the API accepts the application", async () => {
    storeChosenStates(["NE"]);
    routeAttestationsPageRequests({
      [APPLY_ROUTE]: successResponse([], 201),
    });
    render(<Page />);

    await tickEveryBoxTypeNameAndContinue();

    await waitFor(() =>
      expect(routerPush).toHaveBeenCalledWith("/privileges/checkout"),
    );
  });

  it("forgets the stored choice of states when the API accepts the application", async () => {
    storeChosenStates(["NE"]);
    routeAttestationsPageRequests({
      [APPLY_ROUTE]: successResponse([], 201),
    });
    render(<Page />);

    await tickEveryBoxTypeNameAndContinue();

    await waitFor(() => expect(routerPush).toHaveBeenCalled());
    expect(readPrivilegeSelection()).toBeNull();
  });

  it("sends no jurisprudence attestation when the PA chose only Nebraska, which has no jurisprudence requirement", async () => {
    storeChosenStates(["NE"]);
    const fetchSpy = routeAttestationsPageRequests();
    render(<Page />);

    await tickEveryBoxTypeNameAndContinue();

    await waitFor(() => expect(routerPush).toHaveBeenCalled());
    expect(await requestBodiesSentTo(fetchSpy, APPLY_ROUTE)).toEqual([
      {
        remote_state_codes: ["NE"],
        attestations: TWO_ATTESTATIONS_EVERY_STATE_ASKS_FOR,
        sworn: true,
        sworn_name: "Jordan Alex Sample",
        proof_document_ids: {},
      },
    ]);
  });

  it("sends Missouri's proof and not Nebraska's when both were uploaded and only Missouri asks for one", async () => {
    storeChosenStates(["MO", "NE"], {
      MO: MISSOURI_PROOF,
      NE: { id: "0b4f8c2e-6d1a-4e3b-9c5f-2a7d8e1f3b4c", fileName: "ne.pdf" },
    });
    const fetchSpy = routeAttestationsPageRequests();
    render(<Page />);

    await tickEveryBoxTypeNameAndContinue();

    await waitFor(() => expect(routerPush).toHaveBeenCalled());
    expect(await requestBodiesSentTo(fetchSpy, APPLY_ROUTE)).toEqual([
      {
        remote_state_codes: ["MO", "NE"],
        attestations: TWO_ATTESTATIONS_EVERY_STATE_ASKS_FOR,
        sworn: true,
        sworn_name: "Jordan Alex Sample",
        proof_document_ids: { MO: MISSOURI_PROOF.id },
      },
    ]);
  });

  it("says the PA can no longer apply in one of their states when they chose Nebraska and Colorado and Colorado is no longer offered", async () => {
    storeChosenStates(["NE", "CO"]);
    routeAttestationsPageRequests();
    render(<Page />);

    expect(
      await screen.findByText(
        "You can no longer apply in one of the states you chose. Go back and choose again.",
      ),
    ).toBeInTheDocument();
  });

  it("applies to Nebraska alone when the PA chose Nebraska and Colorado and Colorado is no longer offered", async () => {
    storeChosenStates(["NE", "CO"]);
    const fetchSpy = routeAttestationsPageRequests();
    render(<Page />);

    await tickEveryBoxTypeNameAndContinue();

    await waitFor(() => expect(routerPush).toHaveBeenCalled());
    expect(await requestBodiesSentTo(fetchSpy, APPLY_ROUTE)).toEqual([
      {
        remote_state_codes: ["NE"],
        attestations: TWO_ATTESTATIONS_EVERY_STATE_ASKS_FOR,
        sworn: true,
        sworn_name: "Jordan Alex Sample",
        proof_document_ids: {},
      },
    ]);
  });

  it("says the attestations changed, and stays on the page, when the API answers that the ones the PA accepted are out of date", async () => {
    storeChosenStates(["NE"]);
    routeAttestationsPageRequests({
      [APPLY_ROUTE]: errorResponse("ATTESTATIONS_OUT_OF_DATE"),
    });
    render(<Page />);

    await tickEveryBoxTypeNameAndContinue();

    expect(
      await screen.findByText(
        "The attestations changed since you opened this page. Read them again and check each one.",
      ),
    ).toBeInTheDocument();
    expect(routerPush).not.toHaveBeenCalled();
  });

  it("loads the attestations a second time when the API answers that the ones the PA accepted are out of date", async () => {
    storeChosenStates(["NE"]);
    const fetchSpy = routeAttestationsPageRequests({
      [APPLY_ROUTE]: errorResponse("ATTESTATIONS_OUT_OF_DATE"),
    });
    render(<Page />);

    await tickEveryBoxTypeNameAndContinue();

    // Once when the page opened, and once after the API refused the application.
    await waitFor(() =>
      expect(
        fetchSpy.mock.calls.filter(([input]) =>
          (input as Request).url.includes("/api/public/attestations"),
        ),
      ).toHaveLength(2),
    );
  });

  it("shows no boxes to tick until the changed attestations have loaded, then both boxes", async () => {
    storeChosenStates(["NE"]);
    const changedAttestations = makePendingResponse();
    routeAttestationsPageRequests({
      [ATTESTATIONS_ROUTE]: [
        successResponse(PRIVILEGE_ATTESTATIONS),
        changedAttestations.waitForAnswer,
      ],
      [APPLY_ROUTE]: errorResponse("ATTESTATIONS_OUT_OF_DATE"),
    });
    render(<Page />);

    await tickEveryBoxTypeNameAndContinue();

    await waitFor(() => expect(screen.queryByRole("checkbox")).toBeNull());
    changedAttestations.answerWith(successResponse(PRIVILEGE_ATTESTATIONS));
    // Nebraska asks for the two attestations every state asks for, and no jurisprudence box.
    expect(await screen.findAllByRole("checkbox")).toHaveLength(2);
  });

  it("says the page couldn't be loaded, with no form under it, when the changed attestations fail to load", async () => {
    storeChosenStates(["NE"]);
    routeAttestationsPageRequests({
      [ATTESTATIONS_ROUTE]: [
        successResponse(PRIVILEGE_ATTESTATIONS),
        errorResponse("INTERNAL_ERROR", 500),
      ],
      [APPLY_ROUTE]: errorResponse("ATTESTATIONS_OUT_OF_DATE"),
    });
    render(<Page />);

    await tickEveryBoxTypeNameAndContinue();

    expect(
      await screen.findByText(
        "We couldn't load your application. Try again later.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Continue" })).toBeNull();
  });

  it.each([
    [
      "STATE_NOT_AVAILABLE",
      "You can no longer apply in one of the states you chose. Go back and choose again.",
    ],
    [
      "DOCUMENT_NOT_CLEAN",
      "A file you uploaded hasn't finished its security check. Wait a minute and try again.",
    ],
    [
      "NOT_ELIGIBLE_FOR_PRIVILEGES",
      "You can't apply for Compact Privileges right now. Your dashboard says why.",
    ],
    ["INTERNAL_ERROR", "We couldn't save your application. Try again."],
  ])(
    "when the API refuses the application with %s, says: %s",
    async (errorCode, message) => {
      storeChosenStates(["NE"]);
      routeAttestationsPageRequests({
        [APPLY_ROUTE]: errorResponse(errorCode),
      });
      render(<Page />);

      await tickEveryBoxTypeNameAndContinue();

      expect(await screen.findByText(message)).toBeInTheDocument();
    },
  );

  it("says the application couldn't be saved when the request never reaches the API", async () => {
    storeChosenStates(["NE"]);
    routeAttestationsPageRequests({
      [APPLY_ROUTE]: () => {
        throw new TypeError("Failed to fetch");
      },
    });
    render(<Page />);

    await tickEveryBoxTypeNameAndContinue();

    expect(
      await screen.findByText("We couldn't save your application. Try again."),
    ).toBeInTheDocument();
  });

  it("sends the PA to the Choose states page when no choice of states is stored", async () => {
    routeAttestationsPageRequests();
    render(<Page />);

    await waitFor(() =>
      expect(routerReplace).toHaveBeenCalledWith("/privileges/states"),
    );
  });

  it("sends the PA to the Choose states page when Colorado, the only state they chose, is no longer offered", async () => {
    storeChosenStates(["CO"]);
    routeAttestationsPageRequests();
    render(<Page />);

    await waitFor(() =>
      expect(routerReplace).toHaveBeenCalledWith("/privileges/states"),
    );
  });

  it("says the page couldn't be loaded when the API fails to give the attestations", async () => {
    storeChosenStates(["NE"]);
    routeAttestationsPageRequests({
      [ATTESTATIONS_ROUTE]: errorResponse("INTERNAL_ERROR", 500),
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
    ["is answered with no attestations", successResponse([])],
    ["fails", errorResponse("INTERNAL_ERROR", 500)],
  ])(
    "keeps showing the second load's two boxes, with no error, when the first load %s after it",
    async (_howTheFirstLoadEnds, firstLoadAnswer) => {
      storeChosenStates(["NE"]);
      const firstLoad = makePendingResponse();
      routeAttestationsPageRequests({
        [ATTESTATIONS_ROUTE]: [
          firstLoad.waitForAnswer,
          successResponse(PRIVILEGE_ATTESTATIONS),
        ],
      });
      const { rerender } = render(<Page />);
      router = { push: routerPush, replace: routerReplace };
      rerender(<Page />);
      await screen.findAllByRole("checkbox");

      firstLoad.answerWith(firstLoadAnswer);
      await letAnsweredRequestsFinish();

      // Nebraska asks for the two attestations every state asks for.
      expect(screen.getAllByRole("checkbox")).toHaveLength(2);
      expect(
        screen.queryByText(
          "We couldn't load your application. Try again later.",
        ),
      ).toBeNull();
    },
  );
});
