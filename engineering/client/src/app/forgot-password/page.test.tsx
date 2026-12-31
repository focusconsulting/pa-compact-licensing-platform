import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { confirmPasswordReset, startPasswordReset } from "src/lib/auth";
import { expectNoAxeViolations } from "src/tests/axe";
import { makeCognitoError } from "src/tests/cognito";
import ForgotPasswordPage from "./page";

const mockPush = vi.hoisted(() => vi.fn());
const mockSearchParams = vi.hoisted(() => ({ current: new URLSearchParams() }));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: mockPush }),
  useSearchParams: () => mockSearchParams.current,
}));
vi.mock("src/lib/auth", async (importOriginal) => ({
  ...(await importOriginal<typeof import("src/lib/auth")>()),
  startPasswordReset: vi.fn(),
  confirmPasswordReset: vi.fn(),
}));

beforeEach(() => {
  vi.clearAllMocks();
  mockSearchParams.current = new URLSearchParams();
  vi.mocked(startPasswordReset).mockResolvedValue(undefined);
  vi.mocked(confirmPasswordReset).mockResolvedValue(undefined);
});

/** Types `email` into the first step, presses Send code, and waits for the step that sets the new password. */
async function requestCodeForEmail(email: string) {
  await userEvent.type(
    screen.getByRole("textbox", { name: /Email address/ }),
    email,
  );
  await userEvent.click(screen.getByRole("button", { name: "Send code" }));
  await screen.findByRole("heading", { name: "Set a new password" });
}

/** Types the emailed `code`, and `newPassword` in both password fields unless `confirmation` differs, then presses Set password. */
async function enterCodeAndNewPassword(
  code: string,
  newPassword: string,
  confirmation = newPassword,
) {
  await userEvent.type(screen.getByRole("textbox", { name: /Code/ }), code);
  await userEvent.type(screen.getByLabelText(/^New password/), newPassword);
  await userEvent.type(
    screen.getByLabelText(/Confirm new password/),
    confirmation,
  );
  await userEvent.click(screen.getByRole("button", { name: "Set password" }));
}

describe("the password reset page", () => {
  it("asks Cognito to send a staff member a code when the address names no sign-in page", async () => {
    const { container } = render(<ForgotPasswordPage />);
    await expectNoAxeViolations(container);

    await requestCodeForEmail("jo@ks.example.gov");

    expect(vi.mocked(startPasswordReset).mock.calls).toEqual([
      ["staff", "jo@ks.example.gov"],
    ]);
  });

  it("says a code was sent if the email has an account, without saying whether it has one", async () => {
    const { container } = render(<ForgotPasswordPage />);

    await requestCodeForEmail("jo@ks.example.gov");

    expect(
      screen.getByText(
        "If jo@ks.example.gov has an account, we've sent a code to it.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText("The code works for one hour."),
    ).toBeInTheDocument();
    await expectNoAxeViolations(container);
  });

  it("sets a staff member's new password with the code typed, and goes to the staff sign-in page saying the password was changed", async () => {
    render(<ForgotPasswordPage />);
    await requestCodeForEmail("jo@ks.example.gov");

    await enterCodeAndNewPassword("123456", "NewPassw0rd!");

    expect(vi.mocked(confirmPasswordReset).mock.calls).toEqual([
      ["staff", "jo@ks.example.gov", "123456", "NewPassw0rd!"],
    ]);
    expect(mockPush.mock.calls).toEqual([["/login?passwordChanged=1"]]);
  });

  it("links back to the PA sign-in page when the address says entry=pa", () => {
    mockSearchParams.current = new URLSearchParams("entry=pa");
    render(<ForgotPasswordPage />);

    expect(
      screen.getByRole("link", { name: "Back to sign in" }),
    ).toHaveAttribute("href", "/pa/login");
  });

  // PAs and staff are kept in separate lists of accounts in Cognito, so the page tells Cognito
  // which of the two the email belongs to.
  it("resets a PA's password, not a staff member's, and goes to the PA sign-in page, when the address says entry=pa", async () => {
    mockSearchParams.current = new URLSearchParams("entry=pa");
    render(<ForgotPasswordPage />);

    await requestCodeForEmail("pat@example.com");
    await enterCodeAndNewPassword("123456", "NewPassw0rd!");

    expect(vi.mocked(startPasswordReset).mock.calls).toEqual([
      ["pa", "pat@example.com"],
    ]);
    expect(vi.mocked(confirmPasswordReset).mock.calls).toEqual([
      ["pa", "pat@example.com", "123456", "NewPassw0rd!"],
    ]);
    expect(mockPush.mock.calls).toEqual([["/pa/login?passwordChanged=1"]]);
  });

  it.each([
    [
      "LimitExceededException",
      "Too many attempts. Wait a few minutes and try again.",
    ],
    ["InternalErrorException", "We could not send a code. Try again."],
  ])(
    "shows beside the email address why no code was sent when Cognito answers %s",
    async (code, message) => {
      vi.mocked(startPasswordReset).mockRejectedValue(makeCognitoError(code));
      render(<ForgotPasswordPage />);

      await userEvent.type(
        screen.getByRole("textbox", { name: /Email address/ }),
        "pat@example.com",
      );
      await userEvent.click(screen.getByRole("button", { name: "Send code" }));

      expect(
        await screen.findByRole("textbox", { name: /Email address/ }),
      ).toHaveAccessibleDescription(message);
    },
  );

  it("says beside the code that it is incorrect, and stays on the page, when Cognito refuses it", async () => {
    vi.mocked(confirmPasswordReset).mockRejectedValue(
      makeCognitoError("CodeMismatchException"),
    );
    render(<ForgotPasswordPage />);
    await requestCodeForEmail("pat@example.com");

    await enterCodeAndNewPassword("000000", "NewPassw0rd!");

    expect(
      await screen.findByRole("textbox", { name: /Code/ }),
    ).toHaveAccessibleDescription(
      "The code works for one hour. That code is incorrect.",
    );
    expect(mockPush).not.toHaveBeenCalled();
  });

  it("says beside the new password that it does not meet the requirements when Cognito refuses it", async () => {
    vi.mocked(confirmPasswordReset).mockRejectedValue(
      makeCognitoError("InvalidPasswordException"),
    );
    render(<ForgotPasswordPage />);
    await requestCodeForEmail("pat@example.com");

    await enterCodeAndNewPassword("123456", "short");

    expect(
      await screen.findByLabelText(/^New password/),
    ).toHaveAccessibleDescription(
      expect.stringContaining("The password does not meet the requirements."),
    );
  });

  it("says the passwords do not match, without asking Cognito, when the two differ", async () => {
    render(<ForgotPasswordPage />);
    await requestCodeForEmail("pat@example.com");

    await enterCodeAndNewPassword("123456", "NewPassw0rd!", "OtherPassw0rd!");

    expect(screen.getByLabelText(/^New password/)).toHaveAccessibleDescription(
      expect.stringContaining("The passwords do not match."),
    );
    expect(confirmPasswordReset).not.toHaveBeenCalled();
  });
});
