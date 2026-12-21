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
import {
  PRIVILEGE_STATES,
  makeAwaitingPayment,
  makeOptions,
} from "src/tests/privilegeData";
import { signInPa } from "src/tests/signedInPa";
import Page from "./page";

vi.mock("src/lib/auth");
vi.mock("src/contexts/AuthContext");
const push = vi.fn();
const replace = vi.fn();
// The same object each render, as Next.js gives, so effects that depend on the router run once.
const router = { push, replace };
vi.mock("next/navigation", () => ({ useRouter: () => router }));
const assign = vi.fn();

const CHECKOUT_URL = "https://checkout.stripe.example/c/pay/cs_test_1";

beforeEach(() => {
  vi.clearAllMocks();
  vi.stubGlobal("location", { ...window.location, assign });
  signInPa();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

/** Answers the page's requests with defaults that `overrides` replaces. */
function routeCheckoutPageRequests(
  overrides: Parameters<typeof routeFetch>[0] = {},
) {
  return routeFetch({
    "GET /api/me/privilege-requests/awaiting-payment": successResponse(
      makeAwaitingPayment(),
    ),
    "GET /api/me/privilege-requests/options": successResponse(makeOptions()),
    "GET /api/public/states": successResponse(PRIVILEGE_STATES),
    "POST /api/me/payments/checkout": successResponse(
      {
        transaction_id: "0d1e2f3a-4b5c-4d6e-8f7a-9b0c1d2e3f4a",
        checkout_url: CHECKOUT_URL,
        amount_cents: 24_500,
      },
      201,
    ),
    ...overrides,
  });
}

async function acceptBothAndPay() {
  await userEvent.click(await screen.findByLabelText(/I understand that/));
  await userEvent.click(screen.getByLabelText(/non-refundable/));
  await userEvent.click(screen.getByRole("button", { name: "Go to payment" }));
}

describe("the review and pay page", () => {
  it("lists each fee with when its privilege would expire, and the total", async () => {
    routeCheckoutPageRequests();
    const { container } = render(<Page />);

    const table = await screen.findByRole("table");
    expect(
      within(table)
        .getAllByRole("row")
        .map((row) => Array.from(row.children).map((cell) => cell.textContent)),
    ).toEqual([
      ["What you're paying for", "Expires", "Fee"],
      ["Compact Privilege in Missouri", "Jun 30, 2027", "$125.00"],
      ["PA Compact Administrative Fee", "", "$10.00"],
      ["Compact Privilege in Oklahoma", "Jun 30, 2027", "$100.00"],
      ["PA Compact Administrative Fee", "", "$10.00"],
      ["Total", "", "$245.00"],
    ]);
    expect(
      screen.getByLabelText(
        "I understand that if I get a Compact Privilege in Missouri and Oklahoma, it expires on Jun 30, 2027, the day my Kansas Qualifying License expires. *",
      ),
    ).toBeInTheDocument();
    await expectNoAxeViolations(container);
  });

  it("goes back to the dashboard, where the requests wait to be paid", async () => {
    routeCheckoutPageRequests();
    render(<Page />);

    expect(await screen.findByRole("link", { name: "Back" })).toHaveAttribute(
      "href",
      "/dashboard",
    );
  });

  it("leaves the expiry blank when a request has none", async () => {
    const awaiting = makeAwaitingPayment();
    awaiting.requests = [{ ...awaiting.requests[0], expires_on: null }];
    routeCheckoutPageRequests({
      "GET /api/me/privilege-requests/awaiting-payment":
        successResponse(awaiting),
    });
    render(<Page />);

    const row = (
      await screen.findByRole("rowheader", {
        name: "Compact Privilege in Missouri",
      })
    ).closest("tr") as HTMLElement;
    expect(
      within(row)
        .getAllByRole("cell")
        .map((cell) => cell.textContent),
    ).toEqual(["", "$125.00"]);
  });

  it("asks the PA to accept the expiry the requests recorded, not the license's expiry today", async () => {
    routeCheckoutPageRequests({
      "GET /api/me/privilege-requests/options": successResponse(
        makeOptions({ qualifying_license_expires_on: "2028-06-30" }),
      ),
    });
    render(<Page />);

    expect(
      await screen.findByLabelText(/it expires on Jun 30, 2027, the day/),
    ).toBeInTheDocument();
  });

  it("asks the PA to accept the license's expiry today when no request recorded one", async () => {
    const awaiting = makeAwaitingPayment();
    awaiting.requests = awaiting.requests.map((request) => ({
      ...request,
      expires_on: null,
    }));
    routeCheckoutPageRequests({
      "GET /api/me/privilege-requests/awaiting-payment":
        successResponse(awaiting),
      "GET /api/me/privilege-requests/options": successResponse(
        makeOptions({ qualifying_license_expires_on: "2028-06-30" }),
      ),
    });
    render(<Page />);

    expect(
      await screen.findByLabelText(/it expires on Jun 30, 2028, the day/),
    ).toBeInTheDocument();
  });

  it("asks for both acknowledgements before paying", async () => {
    const fetchSpy = routeCheckoutPageRequests();
    render(<Page />);

    await userEvent.click(
      await screen.findByRole("button", { name: "Go to payment" }),
    );

    expect(await errorSummaryLinks("Fix these before you pay")).toEqual([
      "Confirm when your Compact Privileges would expire",
      "Accept that fees are non-refundable",
    ]);
    expect(
      await requestBodiesSentTo(fetchSpy, "POST /api/me/payments/checkout"),
    ).toEqual([]);
  });

  it("starts a checkout for every request awaiting payment and goes to pay", async () => {
    const fetchSpy = routeCheckoutPageRequests();
    render(<Page />);

    await acceptBothAndPay();

    await waitFor(() => expect(assign).toHaveBeenCalledWith(CHECKOUT_URL));
    expect(
      await requestBodiesSentTo(fetchSpy, "POST /api/me/payments/checkout"),
    ).toEqual([
      {
        privilege_request_ids: makeAwaitingPayment().requests.map(
          ({ id }) => id,
        ),
      },
    ]);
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
    "says what went wrong when the checkout fails with %s",
    async (code, message) => {
      routeCheckoutPageRequests({
        "POST /api/me/payments/checkout": errorResponse(code),
      });
      render(<Page />);

      await acceptBothAndPay();

      expect(await screen.findByText(message)).toBeInTheDocument();
      expect(
        screen.getByRole("button", { name: "Go to payment" }),
      ).toBeEnabled();
    },
  );

  it("says the payment could not start when the network fails", async () => {
    routeCheckoutPageRequests({
      "POST /api/me/payments/checkout": () => {
        throw new TypeError("Failed to fetch");
      },
    });
    render(<Page />);

    await acceptBothAndPay();

    expect(
      await screen.findByText("We couldn't start your payment. Try again."),
    ).toBeInTheDocument();
  });

  it("sends a PA with nothing to pay to the dashboard", async () => {
    routeCheckoutPageRequests({
      "GET /api/me/privilege-requests/awaiting-payment": successResponse({
        requests: [],
        total_cents: 0,
      }),
    });
    render(<Page />);

    await waitFor(() => expect(replace).toHaveBeenCalledWith("/dashboard"));
  });

  it("sends a PA who can no longer apply to the dashboard", async () => {
    routeCheckoutPageRequests({
      "GET /api/me/privilege-requests/options": errorResponse(
        "NOT_ELIGIBLE_FOR_PRIVILEGES",
      ),
    });
    render(<Page />);

    await waitFor(() => expect(replace).toHaveBeenCalledWith("/dashboard"));
  });

  it("says the page cannot be loaded when a state it names is not listed", async () => {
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

  // Protects against updating a page that is no longer on screen.
  it.each([
    ["loads", {}],
    [
      "fails",
      {
        "GET /api/me/privilege-requests/awaiting-payment": errorResponse(
          "INTERNAL_ERROR",
          500,
        ),
      },
    ],
  ])(
    "renders nothing when the requests %s after the page is unmounted",
    async (_, overrides) => {
      routeCheckoutPageRequests(overrides);
      const { unmount, container } = render(<Page />);
      unmount();

      await new Promise((resolve) => {
        setTimeout(resolve, 0);
      });

      expect(container).toBeEmptyDOMElement();
    },
  );
});
