import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { useAuth } from "src/contexts/AuthContext";
import { makeCognitoError } from "src/tests/cognito";
import SignInSteps, {
  appCodeErrorKey,
  codeErrorKey,
  passwordErrorKey,
} from "./SignInSteps";

vi.mock("src/contexts/AuthContext");

const mockCompleteNewPassword = vi.fn();
const onChallenge = vi.fn();
const onSignedIn = vi.fn();
const onStartOver = vi.fn();

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(useAuth).mockReturnValue({
    completeNewPassword: mockCompleteNewPassword,
  } as unknown as ReturnType<typeof useAuth>);
});

/** Renders the sign-in steps for kim@example.com at the step `challenge`, which is what Cognito asked for after the password. */
function renderSignInSteps(
  challenge: Parameters<typeof SignInSteps>[0]["challenge"],
) {
  return render(
    <SignInSteps
      email="kim@example.com"
      challenge={challenge}
      onChallenge={onChallenge}
      onSignedIn={onSignedIn}
      onStartOver={onStartOver}
    />,
  );
}

describe("the steps after the password at sign-in", () => {
  it("offers help for a lost code when asking for one, and not when setting up the app", () => {
    const { unmount } = renderSignInSteps({
      type: "totpRequired",
      user: {} as never,
    });
    expect(
      screen.getByRole("link", { name: "Can't get a code?" }),
    ).toHaveAttribute("href", "/cant-get-a-code");
    unmount();

    renderSignInSteps({
      type: "totpSetupRequired",
      user: {} as never,
      secret: "JBSWY3DPEHPK3PXP",
    });
    expect(
      screen.queryByRole("link", { name: "Can't get a code?" }),
    ).not.toBeInTheDocument();
  });

  it("calls onChallenge with the next sign-in step, and not onSignedIn, when a new password leads to setting up an authenticator app", async () => {
    const authenticatorSetupStep = {
      type: "totpSetupRequired",
      user: {},
      secret: "JBSWY3DPEHPK3PXP",
    };
    mockCompleteNewPassword.mockResolvedValue(authenticatorSetupStep);
    renderSignInSteps({
      type: "newPasswordRequired",
      user: {} as never,
      userAttributes: {},
    });

    await userEvent.type(screen.getByLabelText(/^New password/), "NewPass123!");
    await userEvent.type(
      screen.getByLabelText(/Confirm new password/),
      "NewPass123!",
    );
    await userEvent.click(screen.getByRole("button", { name: "Set password" }));

    expect(onChallenge).toHaveBeenCalledWith(authenticatorSetupStep);
    expect(onSignedIn).not.toHaveBeenCalled();
  });
});

describe("the message for a code Cognito refuses", () => {
  it.each([
    ["CodeMismatchException", "error.codeIncorrect"],
    ["EnableSoftwareTokenMFAException", "error.codeIncorrect"],
    ["ExpiredCodeException", "error.codeExpired"],
    ["LimitExceededException", "error.tooManyAttempts"],
    ["TooManyFailedAttemptsException", "error.tooManyAttempts"],
    ["InternalErrorException", "error.codeNotAccepted"],
  ])("gives Cognito's %s the message under the key %s", (code, key) => {
    expect(codeErrorKey(makeCognitoError(code))).toBe(key);
  });

  it("gives a failure that is not a Cognito error the message that the code was not accepted", () => {
    expect(codeErrorKey("network down")).toBe("error.codeNotAccepted");
  });
});

describe("the message for an authenticator app code Cognito refuses", () => {
  it("tells the person to enter the app's next code when Cognito says the code expired or was used", () => {
    expect(appCodeErrorKey(makeCognitoError("ExpiredCodeException"))).toBe(
      "error.appCodeExpired",
    );
  });

  it("is the same as for an emailed code when Cognito refuses the code for another reason", () => {
    expect(appCodeErrorKey(makeCognitoError("CodeMismatchException"))).toBe(
      codeErrorKey(makeCognitoError("CodeMismatchException")),
    );
  });
});

describe("the message for a new password Cognito refuses", () => {
  it("says the password does not meet the requirements when Cognito's rules refuse it", () => {
    expect(passwordErrorKey(makeCognitoError("InvalidPasswordException"))).toBe(
      "error.passwordRejected",
    );
  });

  it("says the password was not changed when Cognito fails for another reason", () => {
    expect(passwordErrorKey(makeCognitoError("InternalErrorException"))).toBe(
      "error.passwordChangeFailed",
    );
  });
});
