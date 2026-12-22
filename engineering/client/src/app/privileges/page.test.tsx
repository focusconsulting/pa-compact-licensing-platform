import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { errorResponse, successResponse } from "src/tests/application";
import { expectNoAxeViolations } from "src/tests/axe";
import { routeFetch } from "src/tests/fetch";
import { makeOptions } from "src/tests/privilegeData";
import { signInPa } from "src/tests/signedInPa";
import Page from "./page";

vi.mock("src/lib/auth");
vi.mock("src/contexts/AuthContext");
const push = vi.fn();
const replace = vi.fn();
// The same object each render, as Next.js gives, so effects that depend on the router run once.
const router = { push, replace };
vi.mock("next/navigation", () => ({ useRouter: () => router }));

beforeEach(() => {
  vi.clearAllMocks();
  signInPa();
});

describe("the how applying works page", () => {
  it("says when the PA was found eligible, how applying works, and what to have ready", async () => {
    routeFetch({
      "GET /api/me/privilege-requests/options": successResponse(makeOptions()),
    });
    const { container } = render(<Page />);

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "Apply for Compact Privileges",
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "Your state of qualifying license found you eligible to apply for Compact Privileges on Oct 20, 2026. Next, you apply to the participating states where you want to practice.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getAllByRole("listitem").map((item) => item.textContent),
    ).toEqual([
      "Choose the states where you want to practice. Practice occurs where the patient is located at the time treatment is rendered.",
      "Meet any requirements those states have, including jurisprudence requirements. Don't practice in a state until your Compact Privilege there shows as active on your dashboard.",
      "Pay the states' Privilege Fee(s), plus the Compact Administrative Fee for each Compact Privilege. Fees are non-refundable.",
      "The states you chose review your application. If you meet a state's requirements, that state authorizes issuance of your Compact Privilege to practice there.",
      "A card to pay with",
      "Anything a state asks you to confirm or send, such as evidence of successful completion of its jurisprudence requirement. A jurisprudence requirement is an assessment of your knowledge of a state's scope of practice laws and rules for PAs.",
    ]);
    await expectNoAxeViolations(container);
  });

  it("goes to choosing states when the PA presses Choose states", async () => {
    routeFetch({
      "GET /api/me/privilege-requests/options": successResponse(makeOptions()),
    });
    render(<Page />);

    await userEvent.click(
      await screen.findByRole("button", { name: "Choose states" }),
    );

    expect(push).toHaveBeenCalledWith("/privileges/states");
  });

  it("sends a PA who cannot apply to the dashboard", async () => {
    routeFetch({
      "GET /api/me/privilege-requests/options": errorResponse(
        "NOT_ELIGIBLE_FOR_PRIVILEGES",
      ),
    });
    render(<Page />);

    await waitFor(() => expect(replace).toHaveBeenCalledWith("/dashboard"));
  });

  it("says the page cannot be loaded when the API fails", async () => {
    routeFetch({
      "GET /api/me/privilege-requests/options": errorResponse(
        "INTERNAL_ERROR",
        500,
      ),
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
    ["loads", successResponse(makeOptions())],
    ["fails", errorResponse("INTERNAL_ERROR", 500)],
  ])(
    "renders nothing when the options %s after the page is unmounted",
    async (_, answer) => {
      routeFetch({ "GET /api/me/privilege-requests/options": answer });
      const { unmount, container } = render(<Page />);
      unmount();

      await new Promise((resolve) => {
        setTimeout(resolve, 0);
      });

      expect(container).toBeEmptyDOMElement();
    },
  );
});
