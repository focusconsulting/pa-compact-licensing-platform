import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  CurrentUser,
  CurrentUserContext,
} from "src/contexts/CurrentUserContext";
import { errorResponse, successResponse } from "src/tests/application";
import { expectNoAxeViolations } from "src/tests/axe";
import { routeFetch } from "src/tests/fetch";
import {
  letAnsweredRequestsFinish,
  makePendingResponse,
} from "src/tests/pendingResponse";
import {
  PRIVILEGE_STATES,
  makePayment,
  makeRequestsAwaitingPayment,
} from "src/tests/privilegeData";
import { signInAsPa } from "src/tests/signIn";
import Page from "./page";

vi.mock("src/lib/auth");
vi.mock("src/contexts/AuthContext");
const routerReplace = vi.fn();
// The same object each render, as Next.js gives, so the page loads once. A test that needs the
// page to load a second time replaces it.
let router = { push: vi.fn(), replace: routerReplace };
vi.mock("next/navigation", () => ({ useRouter: () => router }));

const AWAITING_PAYMENT_ROUTE =
  "GET /api/me/privilege-requests/awaiting-payment";
const PAYMENTS_ROUTE = "GET /api/me/transactions";
/** The API's answer once the payment is confirmed: no application awaits payment. */
const NOTHING_AWAITING_PAYMENT_RESPONSE = successResponse({
  requests: [],
  total_cents: 0,
});
/** The API's answer while the payment is not confirmed yet: both applications still await payment. */
const BOTH_STILL_AWAITING_PAYMENT_RESPONSE = successResponse(
  makeRequestsAwaitingPayment(),
);
/** How long the page waits between two checks of whether the payment is confirmed. */
const MILLISECONDS_BETWEEN_CHECKS = 2000;
const STILL_CONFIRMING_MESSAGE =
  "We're still confirming your payment. Check your dashboard in a few minutes.";

beforeEach(() => {
  vi.clearAllMocks();
  signInAsPa();
});

afterEach(() => {
  vi.useRealTimers();
});

/**
 * Answers the page's requests: nothing awaits payment, the PA's one payment is the one
 * `makePayment` makes, and every state the fixtures name, unless `overrides` gives another
 * answer for a route.
 */
function routePaidPageRequests(
  overrides: Parameters<typeof routeFetch>[0] = {},
) {
  return routeFetch({
    [AWAITING_PAYMENT_ROUTE]: NOTHING_AWAITING_PAYMENT_RESPONSE,
    [PAYMENTS_ROUTE]: successResponse([makePayment()]),
    "GET /api/public/states": successResponse(PRIVILEGE_STATES),
    ...overrides,
  });
}

/** Makes the PA's payment for the application to Missouri alone: its privilege fee and administrative fee. */
function makePaymentForMissouriAlone() {
  const payment = makePayment();
  return {
    ...payment,
    fees: payment.fees.filter((fee) => fee.remote_state_code === "MO"),
  };
}

/** Shows the page to a signed-in user whose email is jordan@sample-pa.example. */
function renderPaidPageForSignedInUser() {
  const user = { email: "jordan@sample-pa.example" } as CurrentUser;
  return render(
    <CurrentUserContext.Provider value={{ user, error: null }}>
      <Page />
    </CurrentUserContext.Provider>,
  );
}

/** The text of each item of the first list on the page made with the tag `listTag`. */
const getItemTextsOfFirstList = (listTag: "ul" | "ol") =>
  Array.from(document.querySelector(listTag)!.children).map(
    (item) => item.textContent,
  );

describe("the page a PA returns to after paying for Compact Privileges", () => {
  it("says the PA applied in Missouri and Oklahoma and paid $245.00 on Oct 22, 2026, and lists the four fees", async () => {
    routePaidPageRequests({
      [PAYMENTS_ROUTE]: successResponse([makePayment()]),
    });
    const { container } = renderPaidPageForSignedInUser();

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "Application submitted",
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "You applied for a Compact Privilege in Missouri and Oklahoma and paid $245.00 on Oct 22, 2026:",
      ),
    ).toBeInTheDocument();
    expect(getItemTextsOfFirstList("ul")).toEqual([
      "Missouri Compact Privilege fee: $125.00",
      "PA Compact Administrative Fee (Missouri): $10.00",
      "Oklahoma Compact Privilege fee: $100.00",
      "PA Compact Administrative Fee (Oklahoma): $10.00",
    ]);
    await expectNoAxeViolations(container);
  });

  it("lists what happens next, naming Missouri and Oklahoma, when the PA paid for both", async () => {
    routePaidPageRequests();
    renderPaidPageForSignedInUser();

    await screen.findByRole("heading", { name: "Application submitted" });
    expect(getItemTextsOfFirstList("ol")).toEqual([
      "Missouri and Oklahoma review your applications for Compact Privileges. Check their status on your dashboard.",
      "Missouri and Oklahoma may contact you directly for more information. If one does, send it within 60 days after your application for Compact Privilege was submitted, or your application will be withdrawn. Fees are non-refundable.",
      "PA Compact will email you each state's decision.",
      "Don't practice in a state until your Compact Privilege there shows as active on your dashboard. Before you practice, check each state's laws and regulations for PAs, for example on supervision or collaboration. Some states require the submission and/or approval of a formal collaborative/supervisory agreement before you commence practice. You must verify each state's prescribing regulations. You may not be authorized to prescribe in a state until you complete its prescribing requirements.",
    ]);
  });

  it("says the PA will be emailed Missouri's decision when they paid for Missouri alone", async () => {
    routePaidPageRequests({
      [PAYMENTS_ROUTE]: successResponse([makePaymentForMissouriAlone()]),
    });
    renderPaidPageForSignedInUser();

    expect(
      await screen.findByText("PA Compact will email you Missouri's decision."),
    ).toBeInTheDocument();
  });

  it("says the receipt was emailed to the signed-in user's address", async () => {
    routePaidPageRequests();
    renderPaidPageForSignedInUser();

    expect(
      await screen.findByText(
        "PA Compact emailed your receipt to jordan@sample-pa.example.",
      ),
    ).toBeInTheDocument();
  });

  it("leaves out the line about the receipt when the signed-in user has not loaded", async () => {
    routePaidPageRequests();
    render(<Page />);

    await screen.findByRole("heading", { name: "Application submitted" });
    expect(screen.queryByText(/emailed your receipt/)).toBeNull();
  });

  it("links to the dashboard under the payment", async () => {
    routePaidPageRequests();
    renderPaidPageForSignedInUser();

    expect(
      await screen.findByRole("link", { name: "Go to your dashboard" }),
    ).toHaveAttribute("href", "/dashboard");
  });

  it("shows the payment when the first check finds applications awaiting payment and the second, two seconds later, finds none", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    routePaidPageRequests({
      [AWAITING_PAYMENT_ROUTE]: [
        BOTH_STILL_AWAITING_PAYMENT_RESPONSE,
        NOTHING_AWAITING_PAYMENT_RESPONSE,
      ],
    });
    renderPaidPageForSignedInUser();

    await act(() => vi.advanceTimersByTimeAsync(MILLISECONDS_BETWEEN_CHECKS));

    expect(
      await screen.findByRole("heading", { name: "Application submitted" }),
    ).toBeInTheDocument();
  });

  it("says the payment is still being confirmed, and stops checking, when five checks each find applications awaiting payment", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const fetchSpy = routePaidPageRequests({
      [AWAITING_PAYMENT_ROUTE]: BOTH_STILL_AWAITING_PAYMENT_RESPONSE,
    });
    renderPaidPageForSignedInUser();

    // Four waits separate the five checks; the further waits show that no sixth check follows.
    await act(() =>
      vi.advanceTimersByTimeAsync(6 * MILLISECONDS_BETWEEN_CHECKS),
    );

    expect(
      await screen.findByText(STILL_CONFIRMING_MESSAGE),
    ).toBeInTheDocument();
    // The five checks are the page's only requests: it loads no payment until one is confirmed.
    expect(fetchSpy).toHaveBeenCalledTimes(5);
  });

  it("links to the dashboard while the payment is still being confirmed", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    routePaidPageRequests({
      [AWAITING_PAYMENT_ROUTE]: BOTH_STILL_AWAITING_PAYMENT_RESPONSE,
    });
    renderPaidPageForSignedInUser();

    await act(() =>
      vi.advanceTimersByTimeAsync(4 * MILLISECONDS_BETWEEN_CHECKS),
    );

    expect(
      await screen.findByRole("link", { name: "Go to your dashboard" }),
    ).toHaveAttribute("href", "/dashboard");
  });

  it("sends the PA to the dashboard, with no error, when the API has no payment of theirs", async () => {
    routePaidPageRequests({ [PAYMENTS_ROUTE]: successResponse([]) });
    renderPaidPageForSignedInUser();

    await vi.waitFor(() =>
      expect(routerReplace).toHaveBeenCalledWith("/dashboard"),
    );
    expect(
      screen.queryByText("We couldn't load your application. Try again later."),
    ).toBeNull();
  });

  it("says the page couldn't be loaded when the API fails to give the PA's payments", async () => {
    routePaidPageRequests({
      [PAYMENTS_ROUTE]: errorResponse("INTERNAL_ERROR", 500),
    });
    renderPaidPageForSignedInUser();

    expect(
      await screen.findByText(
        "We couldn't load your application. Try again later.",
      ),
    ).toBeInTheDocument();
  });

  // The page drops the answer to a load once it has started another, or has been left. A page
  // that has been left shows nothing either way, so these tests make the page load twice, by
  // giving it a new router, and end the first load last. In each, the first load's first check
  // waits for the test, and the second load finds the payment for Missouri and Oklahoma.
  it.each([
    [
      "finds a payment for Missouri alone",
      NOTHING_AWAITING_PAYMENT_RESPONSE,
      successResponse([makePaymentForMissouriAlone()]),
    ],
    [
      "finds applications still awaiting payment at each of its five checks",
      BOTH_STILL_AWAITING_PAYMENT_RESPONSE,
      successResponse([makePayment()]),
    ],
    [
      "fails to load the payments",
      NOTHING_AWAITING_PAYMENT_RESPONSE,
      errorResponse("INTERNAL_ERROR", 500),
    ],
  ])(
    "keeps showing the second load's payment for Missouri and Oklahoma, and nothing else, when the first load %s after it",
    async (
      _howTheFirstLoadEnds,
      firstLoadFirstCheckAnswer,
      firstLoadPaymentsAnswer,
    ) => {
      vi.useFakeTimers({ shouldAdvanceTime: true });
      const firstLoadFirstCheck = makePendingResponse();
      routePaidPageRequests({
        [AWAITING_PAYMENT_ROUTE]: [
          firstLoadFirstCheck.waitForAnswer,
          NOTHING_AWAITING_PAYMENT_RESPONSE,
          // The first load's later checks, if it makes any.
          BOTH_STILL_AWAITING_PAYMENT_RESPONSE,
        ],
        [PAYMENTS_ROUTE]: [
          successResponse([makePayment()]),
          firstLoadPaymentsAnswer,
        ],
      });
      const { rerender } = renderPaidPageForSignedInUser();
      router = { push: vi.fn(), replace: routerReplace };
      rerender(
        <CurrentUserContext.Provider
          value={{
            user: { email: "jordan@sample-pa.example" } as CurrentUser,
            error: null,
          }}
        >
          <Page />
        </CurrentUserContext.Provider>,
      );
      await screen.findByText(/in Missouri and Oklahoma and paid \$245.00/);

      firstLoadFirstCheck.answerWith(firstLoadFirstCheckAnswer);
      await act(() =>
        vi.advanceTimersByTimeAsync(4 * MILLISECONDS_BETWEEN_CHECKS),
      );
      await letAnsweredRequestsFinish();

      expect(
        screen.getByText(/in Missouri and Oklahoma and paid \$245.00/),
      ).toBeInTheDocument();
      expect(screen.queryByText(STILL_CONFIRMING_MESSAGE)).toBeNull();
      expect(
        screen.queryByText(
          "We couldn't load your application. Try again later.",
        ),
      ).toBeNull();
    },
  );
});
