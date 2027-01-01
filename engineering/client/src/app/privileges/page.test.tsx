import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { errorResponse, successResponse } from "src/tests/application";
import { expectNoAxeViolations } from "src/tests/axe";
import { routeFetch } from "src/tests/fetch";
import {
  letAnsweredRequestsFinish,
  makePendingResponse,
} from "src/tests/pendingResponse";
import { makePrivilegeOptions } from "src/tests/privilegeData";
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
  signInAsPa();
});

describe("the page that says how applying for Compact Privileges works", () => {
  it("says the PA was found eligible on Oct 20, 2026 when the API gives that date", async () => {
    routeFetch({
      [OPTIONS_ROUTE]: successResponse(
        makePrivilegeOptions({ eligible_since: "2026-10-20T15:00:00Z" }),
      ),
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
    await expectNoAxeViolations(container);
  });

  it("lists the four steps of applying, in order", async () => {
    routeFetch({ [OPTIONS_ROUTE]: successResponse(makePrivilegeOptions()) });
    render(<Page />);

    await screen.findByRole("heading", { level: 1 });
    expect(
      Array.from(document.querySelectorAll("ol > li")).map(
        (step) => step.textContent,
      ),
    ).toEqual([
      "Choose the states where you want to practice. Practice occurs where the patient is located at the time treatment is rendered.",
      "Meet any requirements those states have, including jurisprudence requirements. Don't practice in a state until your Compact Privilege there shows as active on your dashboard.",
      "Pay the states' Privilege Fee(s), plus the Compact Administrative Fee for each Compact Privilege. Fees are non-refundable.",
      "The states you chose review your application. If you meet a state's requirements, that state authorizes issuance of your Compact Privilege to practice there.",
    ]);
  });

  it("lists the two things to have ready: a card, and anything a state asks for", async () => {
    routeFetch({ [OPTIONS_ROUTE]: successResponse(makePrivilegeOptions()) });
    render(<Page />);

    await screen.findByRole("heading", { level: 1 });
    expect(
      Array.from(document.querySelectorAll("ul.usa-list > li")).map(
        (thingToHaveReady) => thingToHaveReady.textContent,
      ),
    ).toEqual([
      "A card to pay with",
      "Anything a state asks you to confirm or send, such as evidence of successful completion of its jurisprudence requirement. A jurisprudence requirement is an assessment of your knowledge of a state's scope of practice laws and rules for PAs.",
    ]);
  });

  it("goes to the Choose states page when the PA presses Choose states", async () => {
    routeFetch({ [OPTIONS_ROUTE]: successResponse(makePrivilegeOptions()) });
    render(<Page />);

    await userEvent.click(
      await screen.findByRole("button", { name: "Choose states" }),
    );

    expect(routerPush).toHaveBeenCalledWith("/privileges/states");
  });

  it("sends the PA to the dashboard when the API answers that they are not eligible for Compact Privileges", async () => {
    routeFetch({
      [OPTIONS_ROUTE]: errorResponse("NOT_ELIGIBLE_FOR_PRIVILEGES"),
    });
    render(<Page />);

    await waitFor(() =>
      expect(routerReplace).toHaveBeenCalledWith("/dashboard"),
    );
  });

  it("says the page couldn't be loaded when the API fails", async () => {
    routeFetch({ [OPTIONS_ROUTE]: errorResponse("INTERNAL_ERROR", 500) });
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
      "is answered with another date",
      successResponse(
        makePrivilegeOptions({ eligible_since: "2026-01-05T15:00:00Z" }),
      ),
    ],
    ["fails", errorResponse("INTERNAL_ERROR", 500)],
  ])(
    "keeps showing the second load's date, with no error, when the first load %s after it",
    async (_howTheFirstLoadEnds, firstLoadAnswer) => {
      const firstLoad = makePendingResponse();
      routeFetch({
        [OPTIONS_ROUTE]: [
          firstLoad.waitForAnswer,
          successResponse(
            makePrivilegeOptions({ eligible_since: "2026-10-20T15:00:00Z" }),
          ),
        ],
      });
      const { rerender } = render(<Page />);
      router = { push: routerPush, replace: routerReplace };
      rerender(<Page />);
      await screen.findByText(/eligible to apply.* on Oct 20, 2026/);

      firstLoad.answerWith(firstLoadAnswer);
      await letAnsweredRequestsFinish();

      expect(
        screen.getByText(/eligible to apply.* on Oct 20, 2026/),
      ).toBeInTheDocument();
      expect(
        screen.queryByText(
          "We couldn't load your application. Try again later.",
        ),
      ).toBeNull();
    },
  );
});
