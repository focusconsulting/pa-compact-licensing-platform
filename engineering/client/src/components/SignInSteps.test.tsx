import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { useAuth } from "src/contexts/AuthContext";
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

function cognitoError(code: string): Error {
  return Object.assign(new Error(code), { code });
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(useAuth).mockReturnValue({
    completeNewPassword: mockCompleteNewPassword,
  } as unknown as ReturnType<typeof useAuth>);
});

function renderSteps(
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

describe("SignInSteps", () => {
  it("offers help for a lost code when asking for one, and not when setting up the app", () => {
    const { unmount } = renderSteps({
      type: "totpRequired",
      user: {} as never,
    });
    expect(
      screen.getByRole("link", { name: "Can't get a code?" }),
    ).toHaveAttribute("href", "/cant-get-a-code");
    unmount();

    renderSteps({
      type: "totpSetupRequired",
      user: {} as never,
      secret: "JBSWY3DPEHPK3PXP",
    });
    expect(
      screen.queryByRole("link", { name: "Can't get a code?" }),
    ).not.toBeInTheDocument();
  });

  it("passes on the next challenge when a new password leads to setting up an app", async () => {
    const next = {
      type: "totpSetupRequired",
      user: {},
      secret: "JBSWY3DPEHPK3PXP",
    };
    mockCompleteNewPassword.mockResolvedValue(next);
    renderSteps({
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

    expect(onChallenge).toHaveBeenCalledWith(next);
    expect(onSignedIn).not.toHaveBeenCalled();
  });
});

describe("codeErrorKey", () => {
  it.each([
    ["CodeMismatchException", "error.codeIncorrect"],
    ["EnableSoftwareTokenMFAException", "error.codeIncorrect"],
    ["ExpiredCodeException", "error.codeExpired"],
    ["LimitExceededException", "error.tooManyAttempts"],
    ["TooManyFailedAttemptsException", "error.tooManyAttempts"],
    ["InternalErrorException", "error.codeNotAccepted"],
  ])("gives %s the message %s", (code, key) => {
    expect(codeErrorKey(cognitoError(code))).toBe(key);
  });

  it("gives a failure that is not a Cognito error the general message", () => {
    expect(codeErrorKey("network down")).toBe("error.codeNotAccepted");
  });
});

describe("appCodeErrorKey", () => {
  it("tells the person to enter the app's next code when Cognito says the code expired or was used, and otherwise reads as an emailed code does", () => {
    expect(appCodeErrorKey(cognitoError("ExpiredCodeException"))).toBe(
      "error.appCodeExpired",
    );
    expect(appCodeErrorKey(cognitoError("CodeMismatchException"))).toBe(
      "error.codeIncorrect",
    );
  });
});

describe("passwordErrorKey", () => {
  it("says a password Cognito's rules refuse does not meet the requirements, and anything else that it was not changed", () => {
    expect(passwordErrorKey(cognitoError("InvalidPasswordException"))).toBe(
      "error.passwordRejected",
    );
    expect(passwordErrorKey(cognitoError("InternalErrorException"))).toBe(
      "error.passwordChangeFailed",
    );
  });
});
