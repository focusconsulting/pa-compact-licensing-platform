import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { useAuth } from "src/contexts/AuthContext";
import { confirmSignUp, resendSignUpCode, signUp } from "src/lib/auth";
import { expectNoAxeViolations } from "src/tests/axe";
import { makeCognitoError } from "src/tests/cognito";
import CreateAccountPage, { signUpErrorKey } from "./page";

const mockPush = vi.hoisted(() => vi.fn());

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: mockPush }),
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock("src/contexts/AuthContext");
vi.mock("src/lib/auth", async (importOriginal) => ({
  ...(await importOriginal<typeof import("src/lib/auth")>()),
  signUp: vi.fn(),
  confirmSignUp: vi.fn(),
  resendSignUpCode: vi.fn(),
}));

const mockSignIn = vi.fn();
const mockVerifyTotpSetup = vi.fn();

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(useAuth).mockReturnValue({
    signIn: mockSignIn,
    verifyTotpSetup: mockVerifyTotpSetup,
  } as unknown as ReturnType<typeof useAuth>);
  vi.mocked(signUp).mockResolvedValue("codeSent");
  vi.mocked(confirmSignUp).mockResolvedValue(undefined);
  vi.mocked(resendSignUpCode).mockResolvedValue(undefined);
  mockSignIn.mockResolvedValue({
    type: "totpSetupRequired",
    user: {},
    secret: "JBSWY3DPEHPK3PXP",
  });
});

/** Types the email pat@example.com and the password Passw0rd-long into the first step, and presses Continue. */
async function enterEmailAndPassword() {
  await userEvent.type(
    screen.getByRole("textbox", { name: /Email address/ }),
    "pat@example.com",
  );
  await userEvent.type(document.getElementById("password")!, "Passw0rd-long");
  await userEvent.click(screen.getByRole("button", { name: "Continue" }));
}

/** Goes through the first two steps as pat@example.com, up to the step that asks for the emailed code. */
async function createAccount() {
  await enterEmailAndPassword();
  await userEvent.click(screen.getByRole("button", { name: "Create account" }));
  await screen.findByRole("heading", { name: "Confirm your email address" });
}

/** Types `code` into the step that asks for the emailed code, and presses Confirm. */
async function confirmEmailWithCode(code: string) {
  await userEvent.type(screen.getByRole("textbox", { name: /Code/ }), code);
  await userEvent.click(screen.getByRole("button", { name: "Confirm" }));
}

describe("creating a PA's account", () => {
  it("opens on a step that asks for an email and password, with a link to the PA sign-in page", async () => {
    const { container } = render(<CreateAccountPage />);

    expect(
      screen.getByRole("heading", { name: "Create an account" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Sign in" })).toHaveAttribute(
      "href",
      "/pa/login",
    );
    await expectNoAxeViolations(container);
  });

  it("asks whether the email address typed is right, without creating the account, when Continue is pressed", async () => {
    const { container } = render(<CreateAccountPage />);

    await enterEmailAndPassword();

    expect(
      screen.getByRole("heading", { name: "Is this email address right?" }),
    ).toBeInTheDocument();
    expect(screen.getByText("pat@example.com")).toBeInTheDocument();
    expect(signUp).not.toHaveBeenCalled();
    await expectNoAxeViolations(container);
  });

  it("creates the account with the email and password typed, and asks for the emailed code, when Create account is pressed", async () => {
    const { container } = render(<CreateAccountPage />);
    await enterEmailAndPassword();

    await userEvent.click(
      screen.getByRole("button", { name: "Create account" }),
    );

    await screen.findByRole("heading", { name: "Confirm your email address" });
    expect(vi.mocked(signUp).mock.calls).toEqual([
      ["pat@example.com", "Passw0rd-long"],
    ]);
    expect(
      screen.getByRole("link", { name: "sign in instead" }),
    ).toHaveAttribute("href", "/pa/login");
    await expectNoAxeViolations(container);
  });

  it("confirms the email with the code typed, signs in as a PA, and asks the PA to set up a sign-in code", async () => {
    render(<CreateAccountPage />);
    await createAccount();

    await confirmEmailWithCode("123456");

    await screen.findByRole("heading", { name: "Set up your sign-in code" });
    expect(vi.mocked(confirmSignUp).mock.calls).toEqual([
      ["pat@example.com", "123456"],
    ]);
    expect(mockSignIn.mock.calls).toEqual([
      ["pa", "pat@example.com", "Passw0rd-long"],
    ]);
  });

  it("goes to the dashboard once the PA enters the first code from their authenticator app", async () => {
    render(<CreateAccountPage />);
    await createAccount();
    await confirmEmailWithCode("123456");

    await userEvent.type(
      await screen.findByRole("textbox", { name: /6-digit code/ }),
      "654321",
    );
    await userEvent.click(screen.getByRole("button", { name: "Continue" }));

    expect(mockPush.mock.calls).toEqual([["/dashboard"]]);
  });

  it("shows the same page for an email that already has an account as for a new one", async () => {
    // The library resolves "codeSent" for both, sending the code again for an existing
    // account, so the page has nothing to tell them apart by.
    const firstRender = render(<CreateAccountPage />);
    await createAccount();
    const newEmailPage = firstRender.container.innerHTML;
    firstRender.unmount();

    const { container } = render(<CreateAccountPage />);
    await createAccount();

    expect(container.innerHTML).toBe(newEmailPage);
  });

  it("goes back to the email and password, keeping them, from the check step", async () => {
    render(<CreateAccountPage />);
    await enterEmailAndPassword();

    await userEvent.click(screen.getByRole("button", { name: "Change" }));

    expect(screen.getByRole("textbox", { name: /Email address/ })).toHaveValue(
      "pat@example.com",
    );
    expect(signUp).not.toHaveBeenCalled();
  });

  // `signUp` resolves "closed" when the PA user pool in Cognito is set to let only administrators
  // create accounts.
  it("says creating an account is not open, with no form, when only an administrator may create one", async () => {
    vi.mocked(signUp).mockResolvedValue("closed");
    render(<CreateAccountPage />);
    await enterEmailAndPassword();

    await userEvent.click(
      screen.getByRole("button", { name: "Create account" }),
    );

    expect(
      await screen.findByText("Creating an account is not open yet."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  });

  it.each([
    [
      "InvalidPasswordException",
      "password",
      "The password does not meet the requirements.",
    ],
    [
      "InvalidParameterException",
      "email",
      "Enter an email address like name@example.com.",
    ],
  ])(
    "goes back to the first step and shows beside the field what to fix when Cognito answers %s",
    async (code, fieldId, message) => {
      vi.mocked(signUp).mockRejectedValue(makeCognitoError(code));
      render(<CreateAccountPage />);
      await enterEmailAndPassword();

      await userEvent.click(
        screen.getByRole("button", { name: "Create account" }),
      );

      expect(await screen.findByText(message)).toBeInTheDocument();
      expect(document.getElementById(fieldId)).toHaveAccessibleDescription(
        expect.stringContaining(message),
      );
    },
  );

  it("stays on the check step with a message when the account could not be created for another reason", async () => {
    vi.mocked(signUp).mockRejectedValue(
      makeCognitoError("InternalErrorException"),
    );
    render(<CreateAccountPage />);
    await enterEmailAndPassword();

    await userEvent.click(
      screen.getByRole("button", { name: "Create account" }),
    );

    expect(
      await screen.findByText("We could not create your account. Try again."),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "Is this email address right?" }),
    ).toBeInTheDocument();
  });

  it("says a wrong code is incorrect, beside the field, and does not sign in", async () => {
    vi.mocked(confirmSignUp).mockRejectedValue(
      makeCognitoError("CodeMismatchException"),
    );
    render(<CreateAccountPage />);
    await createAccount();

    await confirmEmailWithCode("000000");

    expect(
      await screen.findByRole("textbox", { name: /Code/ }),
    ).toHaveAccessibleDescription("That code is incorrect.");
    expect(mockSignIn).not.toHaveBeenCalled();
  });

  it("sends a new code to the email, and says so, when Send a new code is pressed", async () => {
    render(<CreateAccountPage />);
    await createAccount();

    await userEvent.click(
      screen.getByRole("button", { name: "Send a new code" }),
    );

    expect(vi.mocked(resendSignUpCode).mock.calls).toEqual([
      ["pat@example.com"],
    ]);
    expect(
      await screen.findByText("We've sent a new code to pat@example.com."),
    ).toBeInTheDocument();
  });

  it("goes to the dashboard when signing in after confirming needs no more steps", async () => {
    mockSignIn.mockResolvedValue({ type: "success", session: {} });
    render(<CreateAccountPage />);
    await createAccount();

    await confirmEmailWithCode("123456");

    expect(mockPush).toHaveBeenCalledWith("/dashboard");
  });

  it("shows the sign-in error when the address is confirmed but signing in is refused", async () => {
    mockSignIn.mockRejectedValue(makeCognitoError("NotAuthorizedException"));
    render(<CreateAccountPage />);
    await createAccount();

    await confirmEmailWithCode("123456");

    expect(
      await screen.findByText("The email address or password is incorrect."),
    ).toBeInTheDocument();
  });

  it("sends a PA who starts over while setting up their sign-in code to the PA sign-in page", async () => {
    render(<CreateAccountPage />);
    await createAccount();
    await confirmEmailWithCode("123456");

    await userEvent.click(
      await screen.findByRole("button", { name: "Start over" }),
    );

    expect(mockPush).toHaveBeenCalledWith("/pa/login");
  });
});

describe("the message when an account can't be created", () => {
  it.each([
    ["LimitExceededException", "error.tooManyAttempts"],
    ["TooManyRequestsException", "error.tooManyAttempts"],
  ])("gives Cognito's %s the message under the key %s", (code, key) => {
    expect(signUpErrorKey(makeCognitoError(code))).toBe(key);
  });

  it("gives a failure that is not a Cognito error the message that the account could not be created", () => {
    expect(signUpErrorKey("network down")).toBe("error.signUpFailed");
  });
});
