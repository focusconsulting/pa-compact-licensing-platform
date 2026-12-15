import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { useAuth } from "src/contexts/AuthContext";
import { confirmSignUp, resendSignUpCode, signUp } from "src/lib/auth";
import { expectNoAxeViolations } from "src/tests/axe";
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

function cognitoError(code: string): Error {
  return Object.assign(new Error(code), { code });
}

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

async function enterDetails(
  email = "pat@example.com",
  typedCharacters = "Passw0rd-long",
) {
  await userEvent.type(
    screen.getByRole("textbox", { name: /Email address/ }),
    email,
  );
  await userEvent.type(document.getElementById("password")!, typedCharacters);
  await userEvent.click(screen.getByRole("button", { name: "Continue" }));
}

async function createAccount() {
  await enterDetails();
  await userEvent.click(screen.getByRole("button", { name: "Create account" }));
  await screen.findByRole("heading", { name: "Confirm your email address" });
}

async function confirmWith(code: string) {
  await userEvent.type(screen.getByRole("textbox", { name: /Code/ }), code);
  await userEvent.click(screen.getByRole("button", { name: "Confirm" }));
}

describe("creating a PA's account", () => {
  it("asks for an email and password, checks the address, confirms it with the emailed code, then sets up the sign-in code and goes to the dashboard", async () => {
    const { container } = render(<CreateAccountPage />);
    expect(
      screen.getByRole("heading", { name: "Create an account" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Sign in" })).toHaveAttribute(
      "href",
      "/pa/login",
    );
    await expectNoAxeViolations(container);

    await enterDetails();
    expect(
      screen.getByRole("heading", { name: "Is this email address right?" }),
    ).toBeInTheDocument();
    expect(screen.getByText("pat@example.com")).toBeInTheDocument();
    await expectNoAxeViolations(container);

    await userEvent.click(
      screen.getByRole("button", { name: "Create account" }),
    );
    await screen.findByRole("heading", { name: "Confirm your email address" });
    expect(signUp).toHaveBeenCalledWith("pat@example.com", "Passw0rd-long");
    expect(
      screen.getByRole("link", { name: "sign in instead" }),
    ).toHaveAttribute("href", "/pa/login");
    await expectNoAxeViolations(container);

    await confirmWith("123456");
    await screen.findByRole("heading", { name: "Set up your sign-in code" });
    expect(confirmSignUp).toHaveBeenCalledWith("pat@example.com", "123456");
    expect(mockSignIn).toHaveBeenCalledWith(
      "pa",
      "pat@example.com",
      "Passw0rd-long",
    );

    await userEvent.type(
      screen.getByRole("textbox", { name: /6-digit code/ }),
      "654321",
    );
    await userEvent.click(screen.getByRole("button", { name: "Continue" }));
    expect(mockPush).toHaveBeenCalledWith("/dashboard");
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
    await enterDetails();

    await userEvent.click(screen.getByRole("button", { name: "Change" }));

    expect(screen.getByRole("textbox", { name: /Email address/ })).toHaveValue(
      "pat@example.com",
    );
    expect(signUp).not.toHaveBeenCalled();
  });

  it("says creating an account is not open, with no form, where only an administrator may create one", async () => {
    vi.mocked(signUp).mockResolvedValue("closed");
    render(<CreateAccountPage />);
    await enterDetails();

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
      vi.mocked(signUp).mockRejectedValue(cognitoError(code));
      render(<CreateAccountPage />);
      await enterDetails();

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
    vi.mocked(signUp).mockRejectedValue(cognitoError("InternalErrorException"));
    render(<CreateAccountPage />);
    await enterDetails();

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
      cognitoError("CodeMismatchException"),
    );
    render(<CreateAccountPage />);
    await createAccount();

    await confirmWith("000000");

    expect(
      await screen.findByRole("textbox", { name: /Code/ }),
    ).toHaveAccessibleDescription("That code is incorrect.");
    expect(mockSignIn).not.toHaveBeenCalled();
  });

  it("sends a new code and says so", async () => {
    render(<CreateAccountPage />);
    await createAccount();

    await userEvent.click(
      screen.getByRole("button", { name: "Send a new code" }),
    );

    expect(resendSignUpCode).toHaveBeenCalledWith("pat@example.com");
    expect(
      await screen.findByText("We've sent a new code to pat@example.com."),
    ).toBeInTheDocument();
  });

  it("goes to the dashboard when signing in after confirming needs no more steps", async () => {
    mockSignIn.mockResolvedValue({ type: "success", session: {} });
    render(<CreateAccountPage />);
    await createAccount();

    await confirmWith("123456");

    expect(mockPush).toHaveBeenCalledWith("/dashboard");
  });

  it("shows the sign-in error when the address is confirmed but signing in is refused", async () => {
    mockSignIn.mockRejectedValue(cognitoError("NotAuthorizedException"));
    render(<CreateAccountPage />);
    await createAccount();

    await confirmWith("123456");

    expect(
      await screen.findByText("The email address or password is incorrect."),
    ).toBeInTheDocument();
  });

  it("sends a PA who starts over while setting up their sign-in code to the PA sign-in page", async () => {
    render(<CreateAccountPage />);
    await createAccount();
    await confirmWith("123456");

    await userEvent.click(
      await screen.findByRole("button", { name: "Start over" }),
    );

    expect(mockPush).toHaveBeenCalledWith("/pa/login");
  });
});

describe("signUpErrorKey", () => {
  it.each([
    ["LimitExceededException", "error.tooManyAttempts"],
    ["TooManyRequestsException", "error.tooManyAttempts"],
  ])("gives %s the message %s", (code, key) => {
    expect(signUpErrorKey(cognitoError(code))).toBe(key);
  });

  it("gives a failure that is not a Cognito error the general message", () => {
    expect(signUpErrorKey("network down")).toBe("error.signUpFailed");
  });
});
