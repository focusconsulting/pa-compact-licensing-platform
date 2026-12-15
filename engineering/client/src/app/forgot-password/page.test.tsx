import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { confirmPasswordReset, startPasswordReset } from "src/lib/auth";
import { expectNoAxeViolations } from "src/tests/axe";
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

function cognitoError(code: string): Error {
  return Object.assign(new Error(code), { code });
}

beforeEach(() => {
  vi.clearAllMocks();
  mockSearchParams.current = new URLSearchParams();
  vi.mocked(startPasswordReset).mockResolvedValue(undefined);
  vi.mocked(confirmPasswordReset).mockResolvedValue(undefined);
});

async function sendCode(email = "pat@example.com") {
  await userEvent.type(
    screen.getByRole("textbox", { name: /Email address/ }),
    email,
  );
  await userEvent.click(screen.getByRole("button", { name: "Send code" }));
  await screen.findByRole("heading", { name: "Set a new password" });
}

async function setPassword(code: string, password: string, confirm = password) {
  await userEvent.type(screen.getByRole("textbox", { name: /Code/ }), code);
  await userEvent.type(screen.getByLabelText(/^New password/), password);
  await userEvent.type(screen.getByLabelText(/Confirm new password/), confirm);
  await userEvent.click(screen.getByRole("button", { name: "Set password" }));
}

describe("the password reset page", () => {
  it("sends a staff member a code, says so without saying whether the email has an account, and sets the new password", async () => {
    const { container } = render(<ForgotPasswordPage />);
    await expectNoAxeViolations(container);

    await sendCode("jo@ks.example.gov");

    expect(startPasswordReset).toHaveBeenCalledWith(
      "staff",
      "jo@ks.example.gov",
    );
    expect(
      screen.getByText(
        "If jo@ks.example.gov has an account, we've sent a code to it.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText("The code works for one hour."),
    ).toBeInTheDocument();
    await expectNoAxeViolations(container);

    await setPassword("123456", "NewPassw0rd!");

    expect(confirmPasswordReset).toHaveBeenCalledWith(
      "staff",
      "jo@ks.example.gov",
      "123456",
      "NewPassw0rd!",
    );
    expect(mockPush).toHaveBeenCalledWith("/login?passwordChanged=1");
  });

  it("resets a PA's password on the PA pool and returns to the PA sign-in page", async () => {
    mockSearchParams.current = new URLSearchParams("entry=pa");
    render(<ForgotPasswordPage />);

    expect(
      screen.getByRole("link", { name: "Back to sign in" }),
    ).toHaveAttribute("href", "/pa/login");
    await sendCode();
    await setPassword("123456", "NewPassw0rd!");

    expect(startPasswordReset).toHaveBeenCalledWith("pa", "pat@example.com");
    expect(mockPush).toHaveBeenCalledWith("/pa/login?passwordChanged=1");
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
      vi.mocked(startPasswordReset).mockRejectedValue(cognitoError(code));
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
      cognitoError("CodeMismatchException"),
    );
    render(<ForgotPasswordPage />);
    await sendCode();

    await setPassword("000000", "NewPassw0rd!");

    expect(
      await screen.findByRole("textbox", { name: /Code/ }),
    ).toHaveAccessibleDescription(
      "The code works for one hour. That code is incorrect.",
    );
    expect(mockPush).not.toHaveBeenCalled();
  });

  it("says beside the new password that it does not meet the requirements when Cognito refuses it", async () => {
    vi.mocked(confirmPasswordReset).mockRejectedValue(
      cognitoError("InvalidPasswordException"),
    );
    render(<ForgotPasswordPage />);
    await sendCode();

    await setPassword("123456", "short");

    expect(
      await screen.findByLabelText(/^New password/),
    ).toHaveAccessibleDescription(
      expect.stringContaining("The password does not meet the requirements."),
    );
  });

  it("says the passwords do not match, without asking Cognito, when the two differ", async () => {
    render(<ForgotPasswordPage />);
    await sendCode();

    await setPassword("123456", "NewPassw0rd!", "OtherPassw0rd!");

    expect(screen.getByLabelText(/^New password/)).toHaveAccessibleDescription(
      expect.stringContaining("The passwords do not match."),
    );
    expect(confirmPasswordReset).not.toHaveBeenCalled();
  });
});
