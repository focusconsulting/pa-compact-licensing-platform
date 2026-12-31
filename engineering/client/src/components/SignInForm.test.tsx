import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { useAuth } from "src/contexts/AuthContext";
import { expectNoAxeViolations } from "src/tests/axe";
import { makeCognitoError } from "src/tests/cognito";
import { typeEmailAndPasswordAndPressSignIn } from "src/tests/signIn";
import SignInForm, { signInErrorKey } from "./SignInForm";

const mockPush = vi.hoisted(() => vi.fn());
const mockSearchParams = vi.hoisted(() => ({ current: new URLSearchParams() }));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: mockPush }),
  useSearchParams: () => mockSearchParams.current,
}));
vi.mock("src/contexts/AuthContext");

/** The sign-in form as the staff sign-in page shows it. */
function StaffSignInForm() {
  return <SignInForm entry="staff" />;
}

const mockSignIn = vi.fn();
const mockCompleteNewPassword = vi.fn();
const mockVerifyTotpSetup = vi.fn();
const mockAnswerTotp = vi.fn();

/** What the sign-in call answers when Cognito asks a new user to set a password. */
const NEW_PASSWORD_REQUIRED_RESULT = {
  type: "newPasswordRequired",
  user: {},
  userAttributes: {},
};

beforeEach(() => {
  vi.clearAllMocks();
  mockSearchParams.current = new URLSearchParams();
  vi.mocked(useAuth).mockReturnValue({
    signIn: mockSignIn,
    completeNewPassword: mockCompleteNewPassword,
    verifyTotpSetup: mockVerifyTotpSetup,
    answerTotp: mockAnswerTotp,
    signOut: vi.fn(),
    isLoading: false,
    idToken: null,
    email: null,
  } as ReturnType<typeof useAuth>);
});

/**
 * Renders the staff sign-in form and signs in as kim@example.com. `signInResult` is what the
 * mocked sign-in call answers.
 */
async function renderAndSignIn(signInResult: object) {
  const user = userEvent.setup();
  mockSignIn.mockResolvedValue(signInResult);
  const view = render(<StaffSignInForm />);
  await typeEmailAndPasswordAndPressSignIn("kim@example.com", "password");
  return { user, ...view };
}

/** Types `newPassword` and `confirmation` into the set-password form and presses Set password. */
async function typeNewPasswordAndPressSetPassword(
  user: ReturnType<typeof userEvent.setup>,
  newPassword: string,
  confirmation: string,
) {
  await user.type(await screen.findByLabelText(/New password/), newPassword);
  await user.type(screen.getByLabelText(/Confirm new password/), confirmation);
  await user.click(screen.getByRole("button", { name: /Set password/i }));
}

describe("the sign-in form", () => {
  it("shows the Sign in heading and button", () => {
    render(<StaffSignInForm />);
    expect(
      screen.getByRole("heading", { name: /Sign in/i }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /Sign in/i }),
    ).toBeInTheDocument();
  });

  it("signs in as staff with the email and password typed, and goes to the dashboard", async () => {
    mockSignIn.mockResolvedValue({ type: "success", session: {} });
    render(<StaffSignInForm />);

    await typeEmailAndPasswordAndPressSignIn("test@example.com", "password123");

    await waitFor(() => expect(mockPush).toHaveBeenCalledWith("/dashboard"));
    expect(mockSignIn.mock.calls).toEqual([
      ["staff", "test@example.com", "password123"],
    ]);
  });

  it("shows who the sign-in is for above the heading", () => {
    render(<SignInForm entry="pa" eyebrow="PAs" />);

    expect(screen.getByText("PAs")).toBeInTheDocument();
  });

  it("shows the links it is given under the form", () => {
    render(
      <SignInForm entry="pa">
        <a href="/forgot-password?entry=pa">Forgot password?</a>
      </SignInForm>,
    );

    expect(
      screen.getByRole("link", { name: "Forgot password?" }),
    ).toHaveAttribute("href", "/forgot-password?entry=pa");
  });

  it("says the person was signed out for being idle when the address says so", () => {
    mockSearchParams.current = new URLSearchParams("signedOut=idle");

    render(<StaffSignInForm />);

    expect(
      screen.getByText(
        "For your security, we signed you out. Sign in to continue.",
      ),
    ).toBeInTheDocument();
  });

  it("says the password was changed when the address says so, and not otherwise", () => {
    mockSearchParams.current = new URLSearchParams("passwordChanged=1");
    const { unmount } = render(<StaffSignInForm />);
    expect(
      screen.getByRole("heading", { name: "Password changed" }),
    ).toBeInTheDocument();
    unmount();

    mockSearchParams.current = new URLSearchParams();
    render(<StaffSignInForm />);
    expect(
      screen.queryByRole("heading", { name: "Password changed" }),
    ).not.toBeInTheDocument();
  });

  it("shows the set-password form when Cognito asks a new user to set a password", async () => {
    await renderAndSignIn(NEW_PASSWORD_REQUIRED_RESULT);

    expect(
      await screen.findByRole("heading", { name: /Set a new password/i }),
    ).toBeInTheDocument();
  });

  it("says the email address or password is incorrect when Cognito refuses them", async () => {
    mockSignIn.mockRejectedValue(makeCognitoError("NotAuthorizedException"));
    render(<StaffSignInForm />);

    await typeEmailAndPasswordAndPressSignIn("bad@example.com", "wrongpass");

    expect(
      await screen.findByText("The email address or password is incorrect."),
    ).toBeInTheDocument();
  });

  it("says the passwords do not match when the two new passwords differ", async () => {
    const { user } = await renderAndSignIn(NEW_PASSWORD_REQUIRED_RESULT);

    await typeNewPasswordAndPressSetPassword(
      user,
      "NewPass123!",
      "DifferentPass!",
    );

    expect(screen.getByText("The passwords do not match.")).toBeInTheDocument();
  });

  it("goes to the dashboard when Cognito accepts a new user's password", async () => {
    const { user } = await renderAndSignIn(NEW_PASSWORD_REQUIRED_RESULT);
    mockCompleteNewPassword.mockResolvedValue({ type: "success", session: {} });

    await typeNewPasswordAndPressSetPassword(
      user,
      "NewPass123!",
      "NewPass123!",
    );

    await waitFor(() => expect(mockPush).toHaveBeenCalledWith("/dashboard"));
  });

  it("says the password does not meet the requirements when Cognito refuses it", async () => {
    const { user } = await renderAndSignIn(NEW_PASSWORD_REQUIRED_RESULT);
    mockCompleteNewPassword.mockRejectedValue(
      makeCognitoError("InvalidPasswordException"),
    );

    await typeNewPasswordAndPressSetPassword(
      user,
      "NewPass123!",
      "NewPass123!",
    );

    expect(
      await screen.findByText("The password does not meet the requirements."),
    ).toBeInTheDocument();
  });

  // A request that never reaches Cognito rejects with a value that is not a Cognito error.
  it("says the sign-in failed when the request never reaches Cognito", async () => {
    mockSignIn.mockRejectedValue("network down");
    render(<StaffSignInForm />);

    await typeEmailAndPasswordAndPressSignIn("a@example.com", "pass");

    expect(
      await screen.findByText("Sign in failed. Try again."),
    ).toBeInTheDocument();
  });

  it("says the password was not changed when the request never reaches Cognito", async () => {
    const { user } = await renderAndSignIn(NEW_PASSWORD_REQUIRED_RESULT);
    mockCompleteNewPassword.mockRejectedValue("network down");

    await typeNewPasswordAndPressSetPassword(
      user,
      "NewPass123!",
      "NewPass123!",
    );

    expect(
      await screen.findByText("The password was not changed. Try again."),
    ).toBeInTheDocument();
  });

  it("has no accessibility errors on the sign-in form", async () => {
    const { container } = render(<StaffSignInForm />);
    await expectNoAxeViolations(container);
  });

  it("has no accessibility errors on the set-password form", async () => {
    const { container } = await renderAndSignIn(NEW_PASSWORD_REQUIRED_RESULT);
    await screen.findByRole("heading", { name: /Set a new password/i });

    await expectNoAxeViolations(container);
  });

  describe("codes from an authenticator app", () => {
    /** The setup key Cognito gives a user who is setting up an authenticator app. */
    const TOTP_SECRET = "JBSWY3DPEHPK3PXP";

    /** Types the code 123456 into the code field and presses Continue. */
    async function enterAuthenticationCode(
      user: ReturnType<typeof userEvent.setup>,
    ) {
      await user.type(
        await screen.findByRole("textbox", { name: /6-digit code/i }),
        "123456",
      );
      await user.click(screen.getByRole("button", { name: /Continue/i }));
    }

    it("sends the code entered and goes to the dashboard when Cognito asks for a code", async () => {
      const cognitoUser = {};
      const { user } = await renderAndSignIn({
        type: "totpRequired",
        user: cognitoUser,
      });
      mockAnswerTotp.mockResolvedValue(undefined);

      await screen.findByRole("heading", {
        name: /Enter your code/i,
      });
      await enterAuthenticationCode(user);

      await waitFor(() => expect(mockPush).toHaveBeenCalledWith("/dashboard"));
      expect(mockAnswerTotp.mock.calls).toEqual([[cognitoUser, "123456"]]);
    });

    it("shows the QR code, the setup key, and a link that opens the authenticator app, when Cognito asks the user to set up an app", async () => {
      await renderAndSignIn({
        type: "totpSetupRequired",
        user: {},
        secret: TOTP_SECRET,
      });

      await screen.findByRole("heading", {
        name: /Set up your sign-in code/i,
      });
      expect(
        screen.getByRole("img", {
          name: /QR code for your authenticator app/i,
        }),
      ).toBeInTheDocument();
      expect(screen.getByTestId("totp-secret")).toHaveTextContent(
        "JBSW Y3DP EHPK 3PXP",
      );
      expect(
        screen.getByRole("link", { name: /open it in your authenticator/i }),
      ).toHaveAttribute(
        "href",
        "otpauth://totp/PA%20Compact%20Data%20System%3Akim%40example.com" +
          "?secret=JBSWY3DPEHPK3PXP&issuer=PA%20Compact%20Data%20System",
      );
    });

    it("sends the first code from the app and goes to the dashboard when the user is setting up an app", async () => {
      const cognitoUser = {};
      const { user } = await renderAndSignIn({
        type: "totpSetupRequired",
        user: cognitoUser,
        secret: TOTP_SECRET,
      });
      mockVerifyTotpSetup.mockResolvedValue(undefined);

      await enterAuthenticationCode(user);

      await waitFor(() => expect(mockPush).toHaveBeenCalledWith("/dashboard"));
      expect(mockVerifyTotpSetup.mock.calls).toEqual([[cognitoUser, "123456"]]);
    });

    it("shows the authenticator app setup, without going to the dashboard, after a new user sets a password", async () => {
      const { user } = await renderAndSignIn(NEW_PASSWORD_REQUIRED_RESULT);
      mockCompleteNewPassword.mockResolvedValue({
        type: "totpSetupRequired",
        user: {},
        secret: TOTP_SECRET,
      });

      await typeNewPasswordAndPressSetPassword(
        user,
        "NewPass123!",
        "NewPass123!",
      );

      expect(
        await screen.findByRole("heading", {
          name: /Set up your sign-in code/i,
        }),
      ).toBeInTheDocument();
      expect(mockPush).not.toHaveBeenCalled();
    });

    it("says the code is incorrect, beside the field and without going to the dashboard, when Cognito refuses it", async () => {
      const { user } = await renderAndSignIn({
        type: "totpRequired",
        user: {},
      });
      mockAnswerTotp.mockRejectedValue(
        makeCognitoError("CodeMismatchException"),
      );

      await enterAuthenticationCode(user);

      expect(
        await screen.findByRole("textbox", { name: /6-digit code/i }),
      ).toHaveAccessibleDescription("That code is incorrect.");
      expect(mockPush).not.toHaveBeenCalled();
    });

    it("says the code was not accepted when the request never reaches Cognito", async () => {
      const { user } = await renderAndSignIn({
        type: "totpRequired",
        user: {},
      });
      mockAnswerTotp.mockRejectedValue("network down");

      await enterAuthenticationCode(user);

      expect(
        await screen.findByText("The code was not accepted. Try again."),
      ).toBeInTheDocument();
    });

    const sessionExpiredError = Object.assign(
      new Error("Invalid session for the user."),
      {
        code: "NotAuthorizedException",
      },
    );

    it("returns to the sign-in form, with the email kept and the password cleared, when the session expires at the code step", async () => {
      const { user } = await renderAndSignIn({
        type: "totpSetupRequired",
        user: {},
        secret: TOTP_SECRET,
      });
      mockVerifyTotpSetup.mockRejectedValue(sessionExpiredError);

      await enterAuthenticationCode(user);

      expect(
        await screen.findByText("Your sign-in timed out. Sign in again."),
      ).toBeInTheDocument();
      expect(
        screen.getByRole("heading", { name: /Sign in/i }),
      ).toBeInTheDocument();
      expect(
        screen.getByRole("textbox", { name: /Email address/i }),
      ).toHaveValue("kim@example.com");
      expect(document.getElementById("password")).toHaveValue("");
    });

    it("says the sign-in timed out when the session expires while setting a password", async () => {
      const { user } = await renderAndSignIn({
        type: "newPasswordRequired",
        user: {},
        userAttributes: {},
      });
      mockCompleteNewPassword.mockRejectedValue(sessionExpiredError);

      await user.type(
        await screen.findByLabelText(/New password/),
        "NewPass123!",
      );
      await user.type(
        screen.getByLabelText(/Confirm new password/),
        "NewPass123!",
      );
      await user.click(screen.getByRole("button", { name: /Set password/i }));

      expect(
        await screen.findByText("Your sign-in timed out. Sign in again."),
      ).toBeInTheDocument();
    });

    it("says the code was not accepted, not that the sign-in timed out, when Cognito refuses a code with a NotAuthorizedException that is not about the session", async () => {
      const { user } = await renderAndSignIn({
        type: "totpRequired",
        user: {},
      });
      mockAnswerTotp.mockRejectedValue(
        Object.assign(new Error("Incorrect username or password."), {
          code: "NotAuthorizedException",
        }),
      );

      await enterAuthenticationCode(user);

      expect(
        await screen.findByText("The code was not accepted. Try again."),
      ).toBeInTheDocument();
      expect(
        screen.queryByText("Your sign-in timed out. Sign in again."),
      ).not.toBeInTheDocument();
    });

    it("returns to the sign-in form, with no error, when Start over is clicked at the code step", async () => {
      const { user } = await renderAndSignIn({
        type: "totpRequired",
        user: {},
      });
      mockAnswerTotp.mockRejectedValue(
        makeCognitoError("CodeMismatchException"),
      );
      await enterAuthenticationCode(user);
      await screen.findByText("That code is incorrect.");

      await user.click(screen.getByRole("button", { name: /Start over/i }));

      expect(
        screen.getByRole("heading", { name: /Sign in/i }),
      ).toBeInTheDocument();
      expect(
        screen.queryByText("That code is incorrect."),
      ).not.toBeInTheDocument();
    });

    it("returns to the sign-in form when Start over is clicked at the set-password step", async () => {
      const { user } = await renderAndSignIn(NEW_PASSWORD_REQUIRED_RESULT);

      await user.click(
        await screen.findByRole("button", { name: /Start over/i }),
      );

      expect(
        screen.getByRole("heading", { name: /Sign in/i }),
      ).toBeInTheDocument();
    });

    it("has no accessibility errors on the authenticator app setup step", async () => {
      const { container } = await renderAndSignIn({
        type: "totpSetupRequired",
        user: {},
        secret: TOTP_SECRET,
      });
      await screen.findByRole("heading", {
        name: /Set up your sign-in code/i,
      });

      await expectNoAxeViolations(container);
    });
  });
});

describe("the message for a sign-in Cognito refuses", () => {
  it.each([
    ["NotAuthorizedException", "error.incorrectEmailOrPassword"],
    ["UserNotFoundException", "error.incorrectEmailOrPassword"],
    ["PasswordResetRequiredException", "error.passwordResetRequired"],
    ["UserNotConfirmedException", "error.notConfirmed"],
    ["LimitExceededException", "error.tooManyAttempts"],
    ["TooManyRequestsException", "error.tooManyAttempts"],
    ["InternalErrorException", "error.signInFailed"],
  ])("gives Cognito's %s the message under the key %s", (code, key) => {
    expect(signInErrorKey(makeCognitoError(code))).toBe(key);
  });
});

// A development build can set NEXT_PUBLIC_DEV_SIGN_IN_PASSWORD, the password every user of the
// Cognito mock shares. The form then lists the mock's users, and clicking one signs in as them.
describe("the sign-in form, in a build that sets the Cognito mock's password", () => {
  /**
   * Renders the PA sign-in form from a fresh import with the password set, because the form
   * decides whether to list the Cognito mock's users when its module loads. The mock's one user
   * is pa.user@demo.example.
   */
  async function renderPaSignInFormWithMockPassword() {
    vi.stubEnv("NEXT_PUBLIC_DEV_SIGN_IN_PASSWORD", "Local-Passw0rd!");
    vi.resetModules();
    vi.doMock("src/lib/devSignIns", () => ({
      listMockUsers: (entry: string) =>
        Promise.resolve([`${entry}.user@demo.example`]),
    }));
    const auth = await import("src/contexts/AuthContext");
    vi.mocked(auth.useAuth).mockReturnValue({
      signIn: mockSignIn,
      completeNewPassword: mockCompleteNewPassword,
      verifyTotpSetup: mockVerifyTotpSetup,
      answerTotp: mockAnswerTotp,
      signOut: vi.fn(),
      isLoading: false,
      idToken: null,
      email: null,
    } as ReturnType<typeof useAuth>);
    const { default: SignInFormWithMockPassword } =
      await import("./SignInForm");
    const view = render(<SignInFormWithMockPassword entry="pa" />);
    vi.unstubAllEnvs();
    return view;
  }

  it("lists the Cognito mock's PA users on the PA sign-in form", async () => {
    await renderPaSignInFormWithMockPassword();

    expect(
      await screen.findByRole("button", { name: "pa.user@demo.example" }),
    ).toBeInTheDocument();
  });

  it("signs in as a PA with the mock's password, and goes to the dashboard, when a listed user is clicked", async () => {
    mockSignIn.mockResolvedValue({ type: "success", session: {} });
    await renderPaSignInFormWithMockPassword();

    await userEvent.click(
      await screen.findByRole("button", { name: "pa.user@demo.example" }),
    );

    expect(mockSignIn.mock.calls).toEqual([
      ["pa", "pa.user@demo.example", "Local-Passw0rd!"],
    ]);
    await waitFor(() => expect(mockPush).toHaveBeenCalledWith("/dashboard"));
  });

  it("fills the form with the email and password it signed in with when a listed user is clicked", async () => {
    mockSignIn.mockResolvedValue({ type: "success", session: {} });
    await renderPaSignInFormWithMockPassword();

    await userEvent.click(
      await screen.findByRole("button", { name: "pa.user@demo.example" }),
    );

    expect(screen.getByRole("textbox", { name: /Email address/i })).toHaveValue(
      "pa.user@demo.example",
    );
    expect(document.getElementById("password")).toHaveValue("Local-Passw0rd!");
  });
});

describe("the sign-in form, in a build that does not set the Cognito mock's password", () => {
  it("shows no list of the Cognito mock's users", () => {
    render(<StaffSignInForm />);

    // "Seeded users" is the heading over the list.
    expect(screen.queryByText("Seeded users")).toBeNull();
  });
});
