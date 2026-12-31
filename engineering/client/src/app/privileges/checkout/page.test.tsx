import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  errorResponse,
  errorSummaryLinks,
  successResponse,
} from "src/tests/application";
import { expectNoAxeViolations } from "src/tests/axe";
import { requestBodiesSentTo, routeFetch } from "src/tests/fetch";
import { getCellTextsByRow } from "src/tests/page";
import {
  letAnsweredRequestsFinish,
  makePendingResponse,
} from "src/tests/pendingResponse";
import {
  PRIVILEGE_STATES,
  makePrivilegeOptions,
  makeRequestsAwaitingPayment,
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
/** Stands in for `window.location.assign`, which sends the browser to another site. */
const sendBrowserTo = vi.fn();

const AWAITING_PAYMENT_ROUTE =
  "GET /api/me/privilege-requests/awaiting-payment";
const OPTIONS_ROUTE = "GET /api/me/privilege-requests/options";
const START_CHECKOUT_ROUTE = "POST /api/me/payments/checkout";
const PAYMENT_PROVIDER_CHECKOUT_URL =
  "https://checkout.stripe.example/c/pay/cs_test_1";

beforeEach(() => {
  vi.clearAllMocks();
  vi.stubGlobal("location", { ...window.location, assign: sendBrowserTo });
  signInAsPa();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

/**
 * Answers the page's requests: the two unpaid applications `makeRequestsAwaitingPayment` makes,
 * the options `makePrivilegeOptions` makes, every state the fixtures name, and a checkout the
 * payment provider opens at `PAYMENT_PROVIDER_CHECKOUT_URL`, unless `overrides` gives another
 * answer for a route.
 */
function routeCheckoutPageRequests(
  overrides: Parameters<typeof routeFetch>[0] = {},
) {
  return routeFetch({
    [AWAITING_PAYMENT_ROUTE]: successResponse(makeRequestsAwaitingPayment()),
    [OPTIONS_ROUTE]: successResponse(makePrivilegeOptions()),
    "GET /api/public/states": successResponse(PRIVILEGE_STATES),
    [START_CHECKOUT_ROUTE]: successResponse(
      {
        transaction_id: "0d1e2f3a-4b5c-4d6e-8f7a-9b0c1d2e3f4a",
        checkout_url: PAYMENT_PROVIDER_CHECKOUT_URL,
        amount_cents: 24_500,
      },
      201,
    ),
    ...overrides,
  });
}

/** Ticks the two acknowledgements, about the expiry date and about refunds, and presses Go to payment. */
async function acceptBothAcknowledgementsAndPressGoToPayment() {
  await userEvent.click(await screen.findByLabelText(/I understand that/));
  await userEvent.click(screen.getByLabelText(/non-refundable/));
  await userEvent.click(screen.getByRole("button", { name: "Go to payment" }));
}

describe("the review and pay page of an application for Compact Privileges", () => {
  it("lists each state's privilege fee with its expiry date, each administrative fee, and the total, when applications to Missouri and Oklahoma await payment", async () => {
    routeCheckoutPageRequests({
      [AWAITING_PAYMENT_ROUTE]: successResponse(makeRequestsAwaitingPayment()),
    });
    const { container } = render(<Page />);

    expect(getCellTextsByRow(await screen.findByRole("table"))).toEqual([
      ["What you're paying for", "Expires", "Fee"],
      ["Compact Privilege in Missouri", "Jun 30, 2027", "$125.00"],
      ["PA Compact Administrative Fee", "", "$10.00"],
      ["Compact Privilege in Oklahoma", "Jun 30, 2027", "$100.00"],
      ["PA Compact Administrative Fee", "", "$10.00"],
      ["Total", "", "$245.00"],
    ]);
    await expectNoAxeViolations(container);
  });

  it("asks the PA to accept that privileges in Missouri and Oklahoma expire on Jun 30, 2027, the day their Kansas license expires", async () => {
    routeCheckoutPageRequests();
    render(<Page />);

    expect(
      await screen.findByLabelText(
        "I understand that if I get a Compact Privilege in Missouri and Oklahoma, it expires on Jun 30, 2027, the day my Kansas Qualifying License expires. *",
      ),
    ).toBeInTheDocument();
  });

  it("links Back to the dashboard", async () => {
    routeCheckoutPageRequests();
    render(<Page />);

    expect(await screen.findByRole("link", { name: "Back" })).toHaveAttribute(
      "href",
      "/dashboard",
    );
  });

  it("leaves the Expires cell empty for an application that has no expiry date", async () => {
    const [applicationToMissouri] = makeRequestsAwaitingPayment().requests;
    routeCheckoutPageRequests({
      [AWAITING_PAYMENT_ROUTE]: successResponse({
        requests: [{ ...applicationToMissouri, expires_on: null }],
        total_cents: 13_500,
      }),
    });
    render(<Page />);

    expect(getCellTextsByRow(await screen.findByRole("table"))).toEqual([
      ["What you're paying for", "Expires", "Fee"],
      ["Compact Privilege in Missouri", "", "$125.00"],
      ["PA Compact Administrative Fee", "", "$10.00"],
      ["Total", "", "$135.00"],
    ]);
  });

  it("asks the PA to accept Jun 30, 2027, the expiry date the applications recorded, when the license now expires on Jun 30, 2028", async () => {
    routeCheckoutPageRequests({
      [OPTIONS_ROUTE]: successResponse(
        makePrivilegeOptions({ qualifying_license_expires_on: "2028-06-30" }),
      ),
    });
    render(<Page />);

    expect(
      await screen.findByLabelText(/it expires on Jun 30, 2027, the day/),
    ).toBeInTheDocument();
  });

  it("asks the PA to accept Jun 30, 2028, the day the license expires, when no application recorded an expiry date", async () => {
    const requestsAwaitingPayment = makeRequestsAwaitingPayment();
    routeCheckoutPageRequests({
      [AWAITING_PAYMENT_ROUTE]: successResponse({
        ...requestsAwaitingPayment,
        requests: requestsAwaitingPayment.requests.map((request) => ({
          ...request,
          expires_on: null,
        })),
      }),
      [OPTIONS_ROUTE]: successResponse(
        makePrivilegeOptions({ qualifying_license_expires_on: "2028-06-30" }),
      ),
    });
    render(<Page />);

    expect(
      await screen.findByLabelText(/it expires on Jun 30, 2028, the day/),
    ).toBeInTheDocument();
  });

  it("asks for both acknowledgements, and starts no payment, when the PA presses Go to payment with neither ticked", async () => {
    const fetchSpy = routeCheckoutPageRequests();
    render(<Page />);

    await userEvent.click(
      await screen.findByRole("button", { name: "Go to payment" }),
    );

    expect(await errorSummaryLinks("Fix these before you pay")).toEqual([
      "Confirm when your Compact Privileges would expire",
      "Accept that fees are non-refundable",
    ]);
    expect(await requestBodiesSentTo(fetchSpy, START_CHECKOUT_ROUTE)).toEqual(
      [],
    );
  });

  it("asks the API to start a payment for both applications awaiting payment when the PA accepts both acknowledgements", async () => {
    const [applicationToMissouri, applicationToOklahoma] =
      makeRequestsAwaitingPayment().requests;
    const fetchSpy = routeCheckoutPageRequests();
    render(<Page />);

    await acceptBothAcknowledgementsAndPressGoToPayment();

    await waitFor(() => expect(sendBrowserTo).toHaveBeenCalled());
    expect(await requestBodiesSentTo(fetchSpy, START_CHECKOUT_ROUTE)).toEqual([
      {
        privilege_request_ids: [
          applicationToMissouri.id,
          applicationToOklahoma.id,
        ],
      },
    ]);
  });

  it("sends the browser to the payment provider's page when the API starts the payment", async () => {
    routeCheckoutPageRequests();
    render(<Page />);

    await acceptBothAcknowledgementsAndPressGoToPayment();

    await waitFor(() =>
      expect(sendBrowserTo).toHaveBeenCalledWith(PAYMENT_PROVIDER_CHECKOUT_URL),
    );
  });

  it.each([
    [
      "CHECKOUT_ALREADY_PAID",
      "You already paid for these applications. Your dashboard shows them.",
    ],
    [
      "INVALID_TRANSITION",
      "You already paid for these applications. Your dashboard shows them.",
    ],
    [
      "PAYMENT_PROVIDER_UNAVAILABLE",
      "Payments aren't working right now. Try again in a few minutes.",
    ],
    ["INTERNAL_ERROR", "We couldn't start your payment. Try again."],
  ])(
    "when the API refuses to start the payment with %s, says: %s",
    async (errorCode, message) => {
      routeCheckoutPageRequests({
        [START_CHECKOUT_ROUTE]: errorResponse(errorCode),
      });
      render(<Page />);

      await acceptBothAcknowledgementsAndPressGoToPayment();

      expect(await screen.findByText(message)).toBeInTheDocument();
    },
  );

  it("lets the PA press Go to payment again after the API refuses to start the payment", async () => {
    routeCheckoutPageRequests({
      [START_CHECKOUT_ROUTE]: errorResponse("PAYMENT_PROVIDER_UNAVAILABLE"),
    });
    render(<Page />);

    await acceptBothAcknowledgementsAndPressGoToPayment();

    await screen.findByText(
      "Payments aren't working right now. Try again in a few minutes.",
    );
    expect(screen.getByRole("button", { name: "Go to payment" })).toBeEnabled();
  });

  it("says the payment couldn't be started when the request never reaches the API", async () => {
    routeCheckoutPageRequests({
      [START_CHECKOUT_ROUTE]: () => {
        throw new TypeError("Failed to fetch");
      },
    });
    render(<Page />);

    await acceptBothAcknowledgementsAndPressGoToPayment();

    expect(
      await screen.findByText("We couldn't start your payment. Try again."),
    ).toBeInTheDocument();
  });

  it("sends the PA to the dashboard when no application awaits payment", async () => {
    routeCheckoutPageRequests({
      [AWAITING_PAYMENT_ROUTE]: successResponse({
        requests: [],
        total_cents: 0,
      }),
    });
    render(<Page />);

    await waitFor(() =>
      expect(routerReplace).toHaveBeenCalledWith("/dashboard"),
    );
  });

  it("sends the PA to the dashboard when the API answers that they are not eligible for Compact Privileges", async () => {
    routeCheckoutPageRequests({
      [OPTIONS_ROUTE]: errorResponse("NOT_ELIGIBLE_FOR_PRIVILEGES"),
    });
    render(<Page />);

    await waitFor(() =>
      expect(routerReplace).toHaveBeenCalledWith("/dashboard"),
    );
  });

  it("says the page couldn't be loaded when the API's list of states lacks a state an application names", async () => {
    routeCheckoutPageRequests({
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
      "is answered with Missouri's application alone",
      successResponse({
        requests: makeRequestsAwaitingPayment().requests.slice(0, 1),
        total_cents: 13_500,
      }),
    ],
    ["fails", errorResponse("INTERNAL_ERROR", 500)],
  ])(
    "keeps showing the second load's total for both applications, with no error, when the first load %s after it",
    async (_howTheFirstLoadEnds, firstLoadAnswer) => {
      const firstLoad = makePendingResponse();
      routeCheckoutPageRequests({
        [AWAITING_PAYMENT_ROUTE]: [
          firstLoad.waitForAnswer,
          successResponse(makeRequestsAwaitingPayment()),
        ],
      });
      const { rerender } = render(<Page />);
      router = { push: routerPush, replace: routerReplace };
      rerender(<Page />);
      const table = await screen.findByRole("table");

      firstLoad.answerWith(firstLoadAnswer);
      await letAnsweredRequestsFinish();

      expect(within(table).getByText("$245.00")).toBeInTheDocument();
      expect(
        screen.queryByText(
          "We couldn't load your application. Try again later.",
        ),
      ).toBeNull();
    },
  );
});
