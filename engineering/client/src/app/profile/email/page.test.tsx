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
import { signInAsPa } from "src/tests/profile";
import Page from "./page";

vi.mock("src/lib/auth");
vi.mock("src/contexts/AuthContext");
const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

const NEW_EMAIL = "jordan.new@example.com";
const REQUEST = "POST /api/me/email-change";
const CONFIRM = "POST /api/me/email-change/confirm";
const waitingRequest = successResponse(
  { new_email: NEW_EMAIL, requested_at: "2026-12-16T15:00:00Z" },
  202,
);

beforeEach(() => {
  vi.clearAllMocks();
  signInAsPa();
});

function routeEmailPage(overrides: Record<string, Response | Response[]> = {}) {
  return routeFetch({
    [REQUEST]: waitingRequest,
    [CONFIRM]: successResponse(makeProfile({ email: NEW_EMAIL })),
    ...overrides,
  });
}

async function enterEmail(email: string) {
  const field = screen.getByRole("textbox", { name: "New email address *" });
  if (email) await userEvent.type(field, email);
  await userEvent.click(screen.getByRole("button", { name: "Send code" }));
}

async function enterCode(code: string) {
  const field = await screen.findByRole("textbox", {
    name: "Enter your 6-digit code *",
  });
  if (code) await userEvent.type(field, code);
  await userEvent.click(screen.getByRole("button", { name: "Confirm" }));
}

describe("Change your email address", () => {
  it("sends the new address and asks for the code emailed to it", async () => {
    const spy = routeEmailPage();
    render(<Page />);

    await enterEmail(NEW_EMAIL);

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
    expect(await requestBodiesSentTo(spy, REQUEST)).toEqual([
      { email: NEW_EMAIL },
    ]);
  });

  it("asks for the code on a number keypad, with at most 6 digits", async () => {
    routeEmailPage();
    render(<Page />);

    await enterEmail(NEW_EMAIL);

    const field = await screen.findByRole("textbox", {
      name: "Enter your 6-digit code *",
    });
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

  it("offers Cancel back to the profile at the code step", async () => {
    routeEmailPage();
    render(<Page />);

    await enterEmail(NEW_EMAIL);

    expect(await screen.findByRole("link", { name: "Cancel" })).toHaveAttribute(
      "href",
      "/profile",
    );
  });

  it("confirms the code and goes back to the profile", async () => {
    const spy = routeEmailPage();
    render(<Page />);
    await enterEmail(NEW_EMAIL);

    await enterCode("042917");

    await waitFor(() =>
      expect(push).toHaveBeenCalledWith("/profile?saved=email"),
    );
    expect(await requestBodiesSentTo(spy, CONFIRM)).toEqual([
      { code: "042917" },
    ]);
  });

  it("passes the accessibility scan at the address step and the code step", async () => {
    routeEmailPage();
    const { container } = render(<Page />);
    await expectNoAxeViolations(container);

    await enterEmail(NEW_EMAIL);

    await screen.findByRole("heading", {
      name: "Confirm your new email address",
    });
    await expectNoAxeViolations(container);
  });

  it("asks for an address when the field is empty, and sends nothing", async () => {
    const spy = routeEmailPage();
    render(<Page />);

    await enterEmail("");

    expect(
      await screen.findAllByText("Enter your new email address."),
    ).toHaveLength(2);
    expect(await requestBodiesSentTo(spy, REQUEST)).toEqual([]);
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
    "shows beside the address why no code was sent when the API answers %s",
    async (code, status, message) => {
      routeEmailPage({ [REQUEST]: errorResponse(code, status) });
      render(<Page />);

      await enterEmail(NEW_EMAIL);

      expect(
        await screen.findByRole("textbox", { name: "New email address *" }),
      ).toHaveAccessibleDescription(message);
    },
  );

  it("says when the code couldn't be sent for another reason", async () => {
    routeEmailPage({ [REQUEST]: errorResponse("INTERNAL_ERROR", 500) });
    render(<Page />);

    await enterEmail(NEW_EMAIL);

    expect(
      await screen.findByText("We couldn't save your changes. Try again."),
    ).toBeVisible();
    expect(screen.getByRole("button", { name: "Send code" })).toBeEnabled();
  });

  it("asks for the code when the field is empty, and sends nothing", async () => {
    const spy = routeEmailPage();
    render(<Page />);
    await enterEmail(NEW_EMAIL);

    await enterCode("");

    expect(
      await screen.findAllByText("Enter the code from the email."),
    ).toHaveLength(2);
    expect(await requestBodiesSentTo(spy, CONFIRM)).toEqual([]);
  });

  it.each(["12345", "abcdef"])(
    "asks for the 6 digits when the code is %s, and sends nothing",
    async (code) => {
      const spy = routeEmailPage();
      render(<Page />);
      await enterEmail(NEW_EMAIL);

      await enterCode(code);

      expect(
        await screen.findByRole("textbox", {
          name: "Enter your 6-digit code *",
        }),
      ).toHaveAccessibleDescription("Enter the 6 digits from the email.");
      expect(await requestBodiesSentTo(spy, CONFIRM)).toEqual([]);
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
    "shows beside the code why the email wasn't changed when the API answers %s",
    async (code, status, message) => {
      routeEmailPage({ [CONFIRM]: errorResponse(code, status) });
      render(<Page />);
      await enterEmail(NEW_EMAIL);

      await enterCode("000000");

      expect(
        await screen.findByRole("textbox", {
          name: "Enter your 6-digit code *",
        }),
      ).toHaveAccessibleDescription(message);
      expect(push).not.toHaveBeenCalled();
    },
  );

  it("requests a new code to the same address and says so", async () => {
    const spy = routeEmailPage({ [REQUEST]: [waitingRequest, waitingRequest] });
    render(<Page />);
    await enterEmail(NEW_EMAIL);

    await userEvent.click(
      await screen.findByRole("button", { name: "Request a new code" }),
    );

    expect(
      await screen.findByText(
        `We've emailed a new 6-digit code to ${NEW_EMAIL}. The code works for 15 minutes.`,
      ),
    ).toBeVisible();
    expect(await requestBodiesSentTo(spy, REQUEST)).toEqual([
      { email: NEW_EMAIL },
      { email: NEW_EMAIL },
    ]);
  });

  it("says beside the code when a new code is refused for too many requests", async () => {
    routeEmailPage({
      [REQUEST]: [waitingRequest, errorResponse("RATE_LIMITED", 429)],
    });
    render(<Page />);
    await enterEmail(NEW_EMAIL);

    await userEvent.click(
      await screen.findByRole("button", { name: "Request a new code" }),
    );

    expect(
      await screen.findByRole("textbox", { name: "Enter your 6-digit code *" }),
    ).toHaveAccessibleDescription(
      "You've asked for 5 codes in the last hour. Try again in an hour.",
    );
  });

  it("goes back to the address step to use a different address", async () => {
    routeEmailPage();
    render(<Page />);
    await enterEmail(NEW_EMAIL);

    await userEvent.click(
      await screen.findByRole("button", {
        name: "Use a different email address",
      }),
    );

    expect(
      screen.getByRole("heading", { name: "Change your email address" }),
    ).toBeVisible();
  });
});
