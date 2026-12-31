import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  errorResponse,
  makeProfile,
  successResponse,
} from "src/tests/application";
import { expectNoAxeViolations } from "src/tests/axe";
import { requestBodiesSentTo, routeFetch } from "src/tests/fetch";
import { signInAsPa } from "src/tests/signIn";
import Page from "./page";

vi.mock("src/lib/auth");
vi.mock("src/contexts/AuthContext");
const routerPush = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: routerPush }) }));

const NEW_EMAIL = "jordan.new@example.com";
const REQUEST_CHANGE_ROUTE = "POST /api/me/email-change";
const CONFIRM_CHANGE_ROUTE = "POST /api/me/email-change/confirm";
const CODE_FIELD_NAME = "Enter your 6-digit code *";
/** The API's answer once it has emailed a code to the new address. */
const CODE_SENT_RESPONSE = successResponse(
  { new_email: NEW_EMAIL, requested_at: "2026-12-16T15:00:00Z" },
  202,
);

beforeEach(() => {
  vi.clearAllMocks();
  signInAsPa();
});

/**
 * Answers the page's requests: the API emails a code to the new address, and accepts the code
 * the PA enters, unless `overrides` gives another answer for a route. A list answers the calls
 * to its route in turn.
 */
function routeEmailPageRequests(
  overrides: Record<string, Response | Response[]> = {},
) {
  return routeFetch({
    [REQUEST_CHANGE_ROUTE]: CODE_SENT_RESPONSE,
    [CONFIRM_CHANGE_ROUTE]: successResponse(makeProfile({ email: NEW_EMAIL })),
    ...overrides,
  });
}

/** Types `email`, which may be empty, as the new address and presses Send code. */
async function typeEmailAndPressSendCode(email: string) {
  const field = screen.getByRole("textbox", { name: "New email address *" });
  if (email) await userEvent.type(field, email);
  await userEvent.click(screen.getByRole("button", { name: "Send code" }));
}

/** Shows the page and takes it to its second step, which asks for the code emailed to `NEW_EMAIL`. */
async function renderEmailPageAtCodeStep() {
  const view = render(<Page />);
  await typeEmailAndPressSendCode(NEW_EMAIL);
  await screen.findByRole("textbox", { name: CODE_FIELD_NAME });
  return view;
}

/** Types `code`, which may be empty, as the emailed code and presses Confirm. */
async function typeCodeAndPressConfirm(code: string) {
  const field = screen.getByRole("textbox", { name: CODE_FIELD_NAME });
  if (code) await userEvent.type(field, code);
  await userEvent.click(screen.getByRole("button", { name: "Confirm" }));
}

describe("the page where a PA changes their email address, at the step that asks for the new address", () => {
  it("has no accessibility errors", async () => {
    routeEmailPageRequests();
    const { container } = render(<Page />);

    await expectNoAxeViolations(container);
  });

  it("sends the new address to the API when the PA presses Send code", async () => {
    const fetchSpy = routeEmailPageRequests();
    await renderEmailPageAtCodeStep();

    expect(await requestBodiesSentTo(fetchSpy, REQUEST_CHANGE_ROUTE)).toEqual([
      { email: NEW_EMAIL },
    ]);
  });

  it("says a code that works for 15 minutes was emailed to the new address when the API sends one", async () => {
    routeEmailPageRequests();
    render(<Page />);

    await typeEmailAndPressSendCode(NEW_EMAIL);

    expect(
      await screen.findByRole("heading", {
        name: "Confirm your new email address",
      }),
    ).toBeVisible();
    expect(
      screen.getByText(
        `We've emailed a 6-digit code to ${NEW_EMAIL}. The code works for 15 minutes.`,
      ),
    ).toBeVisible();
  });

  it("asks for an address, and sends nothing, when the PA presses Send code with the field empty", async () => {
    const fetchSpy = routeEmailPageRequests();
    render(<Page />);

    await typeEmailAndPressSendCode("");

    // The message shows twice: in the list of things to fix, and beside the field.
    expect(
      await screen.findAllByText("Enter your new email address."),
    ).toHaveLength(2);
    expect(await requestBodiesSentTo(fetchSpy, REQUEST_CHANGE_ROUTE)).toEqual(
      [],
    );
  });

  it.each([
    [
      "VALIDATION_ERROR",
      422,
      "Enter an email address like name@example.com, other than the one you use now.",
    ],
    [
      "RATE_LIMITED",
      429,
      "You've asked for 5 codes in the last hour. Try again in an hour.",
    ],
  ])(
    "when the API refuses to send a code with %s (status %i), says beside the address: %s",
    async (errorCode, status, message) => {
      routeEmailPageRequests({
        [REQUEST_CHANGE_ROUTE]: errorResponse(errorCode, status),
      });
      render(<Page />);

      await typeEmailAndPressSendCode(NEW_EMAIL);

      expect(
        await screen.findByRole("textbox", { name: "New email address *" }),
      ).toHaveAccessibleDescription(message);
    },
  );

  it("says the changes couldn't be saved, and lets the PA press Send code again, when the API fails", async () => {
    routeEmailPageRequests({
      [REQUEST_CHANGE_ROUTE]: errorResponse("INTERNAL_ERROR", 500),
    });
    render(<Page />);

    await typeEmailAndPressSendCode(NEW_EMAIL);

    expect(
      await screen.findByText("We couldn't save your changes. Try again."),
    ).toBeVisible();
    expect(screen.getByRole("button", { name: "Send code" })).toBeEnabled();
  });
});

describe("the page where a PA changes their email address, at the step that asks for the emailed code", () => {
  it("has no accessibility errors", async () => {
    routeEmailPageRequests();
    const { container } = await renderEmailPageAtCodeStep();

    await expectNoAxeViolations(container);
  });

  it("asks for the code on a number keypad, as a one-time code of exactly 6 digits", async () => {
    routeEmailPageRequests();
    await renderEmailPageAtCodeStep();

    const field = screen.getByRole("textbox", { name: CODE_FIELD_NAME });
    expect({
      inputMode: field.getAttribute("inputmode"),
      autoComplete: field.getAttribute("autocomplete"),
      pattern: field.getAttribute("pattern"),
      maxLength: field.getAttribute("maxlength"),
    }).toEqual({
      inputMode: "numeric",
      autoComplete: "one-time-code",
      pattern: "[0-9]{6}",
      maxLength: "6",
    });
  });

  it("links Cancel to the profile", async () => {
    routeEmailPageRequests();
    await renderEmailPageAtCodeStep();

    expect(screen.getByRole("link", { name: "Cancel" })).toHaveAttribute(
      "href",
      "/profile",
    );
  });

  it("sends the code to the API when the PA presses Confirm", async () => {
    const fetchSpy = routeEmailPageRequests();
    await renderEmailPageAtCodeStep();

    await typeCodeAndPressConfirm("042917");

    await waitFor(() => expect(routerPush).toHaveBeenCalled());
    expect(await requestBodiesSentTo(fetchSpy, CONFIRM_CHANGE_ROUTE)).toEqual([
      { code: "042917" },
    ]);
  });

  it("goes back to the profile, which says the email address is changed, when the API accepts the code", async () => {
    routeEmailPageRequests();
    await renderEmailPageAtCodeStep();

    await typeCodeAndPressConfirm("042917");

    await waitFor(() =>
      expect(routerPush).toHaveBeenCalledWith("/profile?saved=email"),
    );
  });

  it("asks for the code, and sends nothing, when the PA presses Confirm with the field empty", async () => {
    const fetchSpy = routeEmailPageRequests();
    await renderEmailPageAtCodeStep();

    await typeCodeAndPressConfirm("");

    // The message shows twice: in the list of things to fix, and beside the field.
    expect(
      await screen.findAllByText("Enter the code from the email."),
    ).toHaveLength(2);
    expect(await requestBodiesSentTo(fetchSpy, CONFIRM_CHANGE_ROUTE)).toEqual(
      [],
    );
  });

  it.each([
    ["12345", "has five digits"],
    ["abcdef", "has letters"],
  ])(
    "asks for the 6 digits, and sends nothing, when the code is %s, which %s",
    async (code) => {
      const fetchSpy = routeEmailPageRequests();
      await renderEmailPageAtCodeStep();

      await typeCodeAndPressConfirm(code);

      expect(
        await screen.findByRole("textbox", { name: CODE_FIELD_NAME }),
      ).toHaveAccessibleDescription("Enter the 6 digits from the email.");
      expect(await requestBodiesSentTo(fetchSpy, CONFIRM_CHANGE_ROUTE)).toEqual(
        [],
      );
    },
  );

  it.each([
    ["VALIDATION_ERROR", 422, "Enter the 6 digits from the email."],
    [
      "CODE_INVALID",
      422,
      `That code is incorrect or has expired. Check the email we sent to ${NEW_EMAIL}. If it says the address already has an account, use a different email address.`,
    ],
    ["NOT_FOUND", 404, "That code no longer works. Request a new code."],
    [
      "USER_EXISTS",
      409,
      "Another account now uses this email address. Use a different one.",
    ],
  ])(
    "when the API refuses the code with %s (status %i), stays on the page and says beside the code: %s",
    async (errorCode, status, message) => {
      routeEmailPageRequests({
        [CONFIRM_CHANGE_ROUTE]: errorResponse(errorCode, status),
      });
      await renderEmailPageAtCodeStep();

      await typeCodeAndPressConfirm("000000");

      expect(
        await screen.findByRole("textbox", { name: CODE_FIELD_NAME }),
      ).toHaveAccessibleDescription(message);
      expect(routerPush).not.toHaveBeenCalled();
    },
  );

  it("asks the API for a code to the same address a second time when the PA presses Request a new code", async () => {
    const fetchSpy = routeEmailPageRequests({
      [REQUEST_CHANGE_ROUTE]: [CODE_SENT_RESPONSE, CODE_SENT_RESPONSE],
    });
    await renderEmailPageAtCodeStep();

    await userEvent.click(
      screen.getByRole("button", { name: "Request a new code" }),
    );

    await screen.findByText(/We've emailed a new 6-digit code/);
    expect(await requestBodiesSentTo(fetchSpy, REQUEST_CHANGE_ROUTE)).toEqual([
      { email: NEW_EMAIL },
      { email: NEW_EMAIL },
    ]);
  });

  it("says a new code was emailed to the same address when the API sends a second one", async () => {
    routeEmailPageRequests({
      [REQUEST_CHANGE_ROUTE]: [CODE_SENT_RESPONSE, CODE_SENT_RESPONSE],
    });
    await renderEmailPageAtCodeStep();

    await userEvent.click(
      screen.getByRole("button", { name: "Request a new code" }),
    );

    expect(
      await screen.findByText(
        `We've emailed a new 6-digit code to ${NEW_EMAIL}. The code works for 15 minutes.`,
      ),
    ).toBeVisible();
  });

  it("says beside the code that the PA has asked for 5 codes in the last hour when the API refuses a new code as too many requests", async () => {
    routeEmailPageRequests({
      [REQUEST_CHANGE_ROUTE]: [
        CODE_SENT_RESPONSE,
        errorResponse("RATE_LIMITED", 429),
      ],
    });
    await renderEmailPageAtCodeStep();

    await userEvent.click(
      screen.getByRole("button", { name: "Request a new code" }),
    );

    await waitFor(() =>
      expect(
        screen.getByRole("textbox", { name: CODE_FIELD_NAME }),
      ).toHaveAccessibleDescription(
        "You've asked for 5 codes in the last hour. Try again in an hour.",
      ),
    );
  });

  it("goes back to the step that asks for the new address when the PA presses Use a different email address", async () => {
    routeEmailPageRequests();
    await renderEmailPageAtCodeStep();

    await userEvent.click(
      screen.getByRole("button", { name: "Use a different email address" }),
    );

    expect(
      screen.getByRole("heading", { name: "Change your email address" }),
    ).toBeVisible();
  });
});
