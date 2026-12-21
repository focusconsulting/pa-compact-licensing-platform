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
  PRIVILEGE_STATES,
  makeAwaitingPayment,
  makePayment,
} from "src/tests/privilegeData";
import { signInPa } from "src/tests/signedInPa";
import Page from "./page";

vi.mock("src/lib/auth");
vi.mock("src/contexts/AuthContext");
const replace = vi.fn();
// Next.js returns the same router object on every render. A new one each time would rerun effects that depend on it.
const router = { push: vi.fn(), replace };
vi.mock("next/navigation", () => ({ useRouter: () => router }));

const NOTHING_AWAITING = successResponse({ requests: [], total_cents: 0 });
const STILL_AWAITING = successResponse(makeAwaitingPayment());

beforeEach(() => {
  vi.clearAllMocks();
  signInPa();
});

afterEach(() => {
  vi.useRealTimers();
});

/** Answers the page's requests with defaults that `overrides` replaces. */
function routePaidPageRequests(
  overrides: Parameters<typeof routeFetch>[0] = {},
) {
  return routeFetch({
    "GET /api/me/privilege-requests/awaiting-payment": NOTHING_AWAITING,
    "GET /api/me/transactions": successResponse([makePayment()]),
    "GET /api/public/states": successResponse(PRIVILEGE_STATES),
    ...overrides,
  });
}

function renderPage() {
  const user = { email: "jordan@sample-pa.example" } as CurrentUser;
  return render(
    <CurrentUserContext.Provider value={{ user, error: null }}>
      <Page />
    </CurrentUserContext.Provider>,
  );
}

describe("the application submitted page", () => {
  it("shows what the PA paid for, where the receipt went, and what happens next", async () => {
    routePaidPageRequests();
    const { container } = renderPage();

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
    expect(
      screen.getAllByRole("listitem").map((item) => item.textContent),
    ).toEqual([
      "Missouri Compact Privilege fee: $125.00",
      "PA Compact Administrative Fee (Missouri): $10.00",
      "Oklahoma Compact Privilege fee: $100.00",
      "PA Compact Administrative Fee (Oklahoma): $10.00",
      "Missouri and Oklahoma review your applications for Compact Privileges. Check their status on your dashboard.",
      "Missouri and Oklahoma may contact you directly for more information. If one does, send it within 60 days after your application for Compact Privilege was submitted, or your application will be withdrawn. Fees are non-refundable.",
      "PA Compact will email you each state's decision.",
      "Don't practice in a state until your Compact Privilege there shows as active on your dashboard. Before you practice, check each state's laws and regulations for PAs, for example on supervision or collaboration. Some states require the submission and/or approval of a formal collaborative/supervisory agreement before you commence practice. You must verify each state's prescribing regulations. You may not be authorized to prescribe in a state until you complete its prescribing requirements.",
    ]);
    expect(
      screen.getByText(
        "PA Compact emailed your receipt to jordan@sample-pa.example.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Go to your dashboard" }),
    ).toHaveAttribute("href", "/dashboard");
    await expectNoAxeViolations(container);
  });

  it("names the one state in each step when the PA paid for one", async () => {
    const payment = makePayment();
    payment.fees = payment.fees.slice(0, 2);
    routePaidPageRequests({
      "GET /api/me/transactions": successResponse([payment]),
    });
    renderPage();

    expect(
      await screen.findByText("PA Compact will email you Missouri's decision."),
    ).toBeInTheDocument();
  });

  it("shows the payment once the API has confirmed it on a later check", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    routePaidPageRequests({
      "GET /api/me/privilege-requests/awaiting-payment": [
        STILL_AWAITING,
        NOTHING_AWAITING,
      ],
    });
    renderPage();

    await act(() => vi.advanceTimersByTimeAsync(2000));

    expect(
      await screen.findByRole("heading", { name: "Application submitted" }),
    ).toBeInTheDocument();
  });

  it("says the payment is still being confirmed after the last check", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const fetchSpy = routePaidPageRequests({
      "GET /api/me/privilege-requests/awaiting-payment": STILL_AWAITING,
    });
    renderPage();

    await act(() => vi.advanceTimersByTimeAsync(4 * 2000));

    expect(
      await screen.findByText(
        "We're still confirming your payment. Check your dashboard in a few minutes.",
      ),
    ).toBeInTheDocument();
    expect(fetchSpy).toHaveBeenCalledTimes(5);
    expect(
      screen.getByRole("link", { name: "Go to your dashboard" }),
    ).toBeInTheDocument();
  });

  it("leaves out the receipt line when the signed-in user has not loaded", async () => {
    routePaidPageRequests();
    render(<Page />);

    await screen.findByRole("heading", { name: "Application submitted" });
    expect(screen.queryByText(/emailed your receipt/)).toBeNull();
  });

  it("sends a PA who has no payment to the dashboard", async () => {
    routePaidPageRequests({
      "GET /api/me/transactions": successResponse([]),
    });
    renderPage();

    await vi.waitFor(() => expect(replace).toHaveBeenCalledWith("/dashboard"));
    expect(
      screen.queryByText("We couldn't load your application. Try again later."),
    ).toBeNull();
  });

  it("says the page cannot be loaded when the API fails", async () => {
    routePaidPageRequests({
      "GET /api/me/transactions": errorResponse("INTERNAL_ERROR", 500),
    });
    renderPage();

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
      "is still not confirmed",
      {
        "GET /api/me/privilege-requests/awaiting-payment": STILL_AWAITING,
      },
    ],
    [
      "fails",
      { "GET /api/me/transactions": errorResponse("INTERNAL_ERROR", 500) },
    ],
  ])(
    "renders nothing when the payment %s after the page is unmounted",
    async (_, overrides) => {
      vi.useFakeTimers({ shouldAdvanceTime: true });
      routePaidPageRequests(overrides);
      const { unmount, container } = renderPage();
      unmount();

      await act(() => vi.advanceTimersByTimeAsync(4 * 2000));

      expect(container).toBeEmptyDOMElement();
    },
  );
});
