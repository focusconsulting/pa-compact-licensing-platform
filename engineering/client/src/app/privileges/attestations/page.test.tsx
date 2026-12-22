import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  errorResponse,
  errorSummaryLinks,
  successResponse,
} from "src/tests/application";
import { expectNoAxeViolations } from "src/tests/axe";
import { requestBodiesSentTo, routeFetch } from "src/tests/fetch";
import { PRIVILEGE_ATTESTATIONS, makeOptions } from "src/tests/privilegeData";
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

/** Keeps a choice of states as the Choose states page does. */
function choose(stateCodes: string[], proofs = {}) {
  sessionStorage.setItem(
    "privilegeSelection",
    JSON.stringify({ stateCodes, proofs }),
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  sessionStorage.clear();
  signInPa();
});

/** Answers the page's requests with defaults that `overrides` replaces. */
function routeAttestationsPageRequests(
  overrides: Parameters<typeof routeFetch>[0] = {},
) {
  return routeFetch({
    "GET /api/me/privilege-requests/options": successResponse(makeOptions()),
    "GET /api/public/attestations": successResponse(PRIVILEGE_ATTESTATIONS),
    "POST /api/me/privilege-requests": successResponse([], 201),
    ...overrides,
  });
}

async function tickEverythingAndContinue() {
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

describe("the attestations page", () => {
  it("shows the attestations, a jurisprudence confirmation for each state that asks, and the sworn statement", async () => {
    choose(["OK", "MO"], { MO: PROOF });
    routeAttestationsPageRequests();
    const { container } = render(<Page />);

    expect(
      await screen.findByRole("heading", {
        level: 2,
        name: "Attestations for Missouri and Oklahoma",
      }),
    ).toBeInTheDocument();
    expect(
      screen.getAllByRole("checkbox").map((box) => box.getAttribute("id")),
    ).toEqual([
      "attestation-patient_location_compliance",
      "attestation-supervision_compliance",
      "jurisprudence-OK",
    ]);
    expect(
      screen.getByText(
        "If a jurisprudence requirement exists, I will complete it.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Oklahoma's practice requirements" }),
    ).toHaveAttribute("href", "https://ok.example/pa-practice");
    await expectNoAxeViolations(container);
  });

  it("lists what is missing when the PA continues with nothing filled in", async () => {
    choose(["OK"]);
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

  it("applies with each current attestation, the sworn name, and the proofs, then goes to review and pay", async () => {
    choose(["OK", "MO"], { MO: PROOF });
    const fetchSpy = routeAttestationsPageRequests();
    render(<Page />);

    await tickEverythingAndContinue();

    await waitFor(() =>
      expect(push).toHaveBeenCalledWith("/privileges/checkout"),
    );
    expect(
      await requestBodiesSentTo(fetchSpy, "POST /api/me/privilege-requests"),
    ).toEqual([
      {
        remote_state_codes: ["MO", "OK"],
        attestations: [
          { code: "patient_location_compliance", version: 1 },
          { code: "supervision_compliance", version: 2 },
          { code: "jurisprudence", version: 1 },
        ],
        sworn: true,
        sworn_name: "Jordan Alex Sample",
        proof_document_ids: { MO: PROOF.id },
      },
    ]);
    expect(sessionStorage.getItem("privilegeSelection")).toBeNull();
  });

  it("neither shows nor sends the jurisprudence attestation when no chosen state asks for it", async () => {
    choose(["NE"]);
    const fetchSpy = routeAttestationsPageRequests();
    render(<Page />);

    await tickEverythingAndContinue();

    await waitFor(() => expect(push).toHaveBeenCalled());
    expect(
      screen.queryByRole("heading", { name: "Jurisprudence confirmation" }),
    ).toBeNull();
    expect(
      (
        await requestBodiesSentTo(fetchSpy, "POST /api/me/privilege-requests")
      )[0].attestations,
    ).toEqual([
      { code: "patient_location_compliance", version: 1 },
      { code: "supervision_compliance", version: 2 },
    ]);
  });

  it("loads the attestations again when they changed since the page loaded them", async () => {
    choose(["NE"]);
    const fetchSpy = routeAttestationsPageRequests({
      "POST /api/me/privilege-requests": errorResponse(
        "ATTESTATIONS_OUT_OF_DATE",
      ),
    });
    render(<Page />);

    await tickEverythingAndContinue();

    expect(
      await screen.findByText(
        "The attestations changed since you opened this page. Read them again and check each one.",
      ),
    ).toBeInTheDocument();
    await waitFor(() =>
      expect(
        fetchSpy.mock.calls.filter(([input]) =>
          (input as Request).url.includes("/api/public/attestations"),
        ),
      ).toHaveLength(2),
    );
    expect(push).not.toHaveBeenCalled();
  });

  it("shows nothing while the changed attestations load, then the new form", async () => {
    choose(["NE"]);
    let answerReload: (response: Response) => void = () => {};
    routeAttestationsPageRequests({
      "GET /api/public/attestations": [
        successResponse(PRIVILEGE_ATTESTATIONS),
        () =>
          new Promise<Response>((resolve) => {
            answerReload = resolve;
          }),
      ],
      "POST /api/me/privilege-requests": errorResponse(
        "ATTESTATIONS_OUT_OF_DATE",
      ),
    });
    render(<Page />);

    await tickEverythingAndContinue();

    await waitFor(() => expect(screen.queryByRole("checkbox")).toBeNull());
    answerReload(successResponse(PRIVILEGE_ATTESTATIONS));
    expect(await screen.findAllByRole("checkbox")).toHaveLength(2);
  });

  it("says the page cannot be loaded, with no form under it, when the changed attestations fail to load", async () => {
    choose(["NE"]);
    routeAttestationsPageRequests({
      "GET /api/public/attestations": [
        successResponse(PRIVILEGE_ATTESTATIONS),
        errorResponse("INTERNAL_ERROR", 500),
      ],
      "POST /api/me/privilege-requests": errorResponse(
        "ATTESTATIONS_OUT_OF_DATE",
      ),
    });
    render(<Page />);

    await tickEverythingAndContinue();

    expect(
      await screen.findByText(
        "We couldn't load your application. Try again later.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Continue" })).toBeNull();
  });

  it("sends a proof only for a chosen state that still asks for one", async () => {
    choose(["MO", "NE"], {
      MO: PROOF,
      NE: { id: "0b4f8c2e-6d1a-4e3b-9c5f-2a7d8e1f3b4c", fileName: "ne.pdf" },
    });
    const fetchSpy = routeAttestationsPageRequests();
    render(<Page />);

    await tickEverythingAndContinue();

    await waitFor(() => expect(push).toHaveBeenCalled());
    expect(
      (
        await requestBodiesSentTo(fetchSpy, "POST /api/me/privilege-requests")
      )[0].proof_document_ids,
    ).toEqual({ MO: PROOF.id });
  });

  it("says a chosen state is no longer open, and applies only to the states still listed", async () => {
    choose(["NE", "CO"]);
    const fetchSpy = routeAttestationsPageRequests();
    render(<Page />);

    expect(
      await screen.findByText(
        "You can no longer apply in one of the states you chose. Go back and choose again.",
      ),
    ).toBeInTheDocument();
    await tickEverythingAndContinue();
    await waitFor(() => expect(push).toHaveBeenCalled());
    expect(
      (
        await requestBodiesSentTo(fetchSpy, "POST /api/me/privilege-requests")
      )[0].remote_state_codes,
    ).toEqual(["NE"]);
  });

  it("asks only for the jurisprudence confirmation and the name when no other attestation is current", async () => {
    choose(["OK"]);
    routeAttestationsPageRequests({
      "GET /api/public/attestations": successResponse(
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
    "says what went wrong when applying fails with %s",
    async (code, message) => {
      choose(["NE"]);
      routeAttestationsPageRequests({
        "POST /api/me/privilege-requests": errorResponse(code),
      });
      render(<Page />);

      await tickEverythingAndContinue();

      expect(await screen.findByText(message)).toBeInTheDocument();
    },
  );

  it("says the application could not be saved when the network fails", async () => {
    choose(["NE"]);
    routeAttestationsPageRequests({
      "POST /api/me/privilege-requests": () => {
        throw new TypeError("Failed to fetch");
      },
    });
    render(<Page />);

    await tickEverythingAndContinue();

    expect(
      await screen.findByText("We couldn't save your application. Try again."),
    ).toBeInTheDocument();
  });

  it("sends a PA who has not chosen states back to choose them", async () => {
    routeAttestationsPageRequests();
    render(<Page />);

    await waitFor(() =>
      expect(replace).toHaveBeenCalledWith("/privileges/states"),
    );
  });

  it("sends a PA back to choose states when none they chose is still open to them", async () => {
    choose(["CO"]);
    routeAttestationsPageRequests();
    render(<Page />);

    await waitFor(() =>
      expect(replace).toHaveBeenCalledWith("/privileges/states"),
    );
  });

  it("says the page cannot be loaded when the API fails", async () => {
    choose(["NE"]);
    routeAttestationsPageRequests({
      "GET /api/public/attestations": errorResponse("INTERNAL_ERROR", 500),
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
      { "GET /api/public/attestations": errorResponse("INTERNAL_ERROR", 500) },
    ],
  ])(
    "renders nothing when the attestations %s after the page is unmounted",
    async (_, overrides) => {
      choose(["NE"]);
      routeAttestationsPageRequests(overrides);
      const { unmount, container } = render(<Page />);
      unmount();

      await new Promise((resolve) => {
        setTimeout(resolve, 0);
      });

      expect(container).toBeEmptyDOMElement();
    },
  );
});
