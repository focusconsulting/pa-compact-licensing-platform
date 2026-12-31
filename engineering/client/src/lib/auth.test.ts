/* eslint-disable max-classes-per-file -- one mock class per SDK constructor */
import { describe, it, expect, vi, beforeEach } from "vitest";
import type { CognitoUserSession } from "amazon-cognito-identity-js";

import { makeCognitoError } from "src/tests/cognito";
import {
  signIn,
  completeNewPassword,
  verifyTotpSetup,
  answerTotp,
  buildAuthenticatorEnrolmentUri,
  isSessionExpired,
  signOut,
  getCurrentSession,
  startPasswordReset,
  confirmPasswordReset,
  lastSignInEntry,
  cognitoErrorCode,
  signUp,
  confirmSignUp,
  resendSignUpCode,
  changePassword,
} from "./auth";

const mockGetCurrentUser = vi.hoisted(() => vi.fn());
const mockAuthenticateUser = vi.hoisted(() => vi.fn());
const mockCompleteNewPasswordChallenge = vi.hoisted(() => vi.fn());
const mockSetAuthenticationFlowType = vi.hoisted(() => vi.fn());
const mockAssociateSoftwareToken = vi.hoisted(() => vi.fn());
const mockForgotPassword = vi.hoisted(() => vi.fn());
const mockConfirmPassword = vi.hoisted(() => vi.fn());
const mockSignUp = vi.hoisted(() => vi.fn());
const mockResendConfirmationCode = vi.hoisted(() => vi.fn());
const mockConfirmRegistration = vi.hoisted(() => vi.fn());

vi.mock("amazon-cognito-identity-js", () => ({
  CognitoUserPool: vi.fn(
    class {
      getCurrentUser = mockGetCurrentUser;

      signUp = mockSignUp;
    },
  ),
  CognitoUser: vi.fn(
    class {
      private readonly username: string;

      constructor({ Username }: { Username: string }) {
        this.username = Username;
      }

      getUsername() {
        return this.username;
      }

      authenticateUser = mockAuthenticateUser;

      setAuthenticationFlowType = mockSetAuthenticationFlowType;

      completeNewPasswordChallenge = mockCompleteNewPasswordChallenge;

      associateSoftwareToken = mockAssociateSoftwareToken;

      forgotPassword = mockForgotPassword;

      confirmPassword = mockConfirmPassword;

      resendConfirmationCode = mockResendConfirmationCode;

      confirmRegistration = mockConfirmRegistration;

      signOut = vi.fn();
    },
  ),
  AuthenticationDetails: vi.fn(),
  CognitoUserAttribute: vi.fn(
    class {
      constructor(readonly data: { Name: string; Value: string }) {}
    },
  ),
}));

beforeEach(() => {
  vi.clearAllMocks();
  vi.restoreAllMocks();
  localStorage.clear();
});

/** Makes Cognito accept the password of the next sign-in and answer with `session`. */
function makeCognitoAcceptThePassword(
  session: CognitoUserSession = {} as CognitoUserSession,
) {
  mockAuthenticateUser.mockImplementation(
    (_: unknown, callbacks: Record<string, Function>) => {
      callbacks.onSuccess(session);
    },
  );
}

// A Cognito user pool is a list of accounts. PAs and staff are kept in separate pools.
describe("the Cognito user pools", () => {
  /**
   * Returns the settings each user pool was created with. The pools are created once per module,
   * so each test loads a fresh copy of the module.
   */
  async function getUserPoolSettingsFromFreshModule() {
    vi.stubEnv("NEXT_PUBLIC_COGNITO_PA_USER_POOL_ID", "local_pa");
    vi.stubEnv("NEXT_PUBLIC_COGNITO_PA_CLIENT_ID", "licensing-local-pa-client");
    vi.stubEnv("NEXT_PUBLIC_COGNITO_USER_POOL_ID", "local_licensing");
    vi.stubEnv("NEXT_PUBLIC_COGNITO_CLIENT_ID", "licensing-local-client");
    vi.resetModules();
    const { CognitoUserPool } = await import("amazon-cognito-identity-js");
    const auth = await import("./auth");
    mockGetCurrentUser.mockReturnValue(null);
    await auth.getCurrentSession();
    vi.unstubAllEnvs();
    return vi.mocked(CognitoUserPool).mock.calls.map(([config]) => config);
  }

  it("creates one user pool for PAs and one for staff, each at the address in NEXT_PUBLIC_COGNITO_ENDPOINT_URL when it is set", async () => {
    vi.stubEnv("NEXT_PUBLIC_COGNITO_ENDPOINT_URL", "http://localhost:9229");

    expect(await getUserPoolSettingsFromFreshModule()).toEqual([
      {
        UserPoolId: "local_pa",
        ClientId: "licensing-local-pa-client",
        endpoint: "http://localhost:9229",
      },
      {
        UserPoolId: "local_licensing",
        ClientId: "licensing-local-client",
        endpoint: "http://localhost:9229",
      },
    ]);
  });

  it("creates the user pools with no address, so the SDK calls Cognito itself, when NEXT_PUBLIC_COGNITO_ENDPOINT_URL is empty", async () => {
    vi.stubEnv("NEXT_PUBLIC_COGNITO_ENDPOINT_URL", "");

    expect(await getUserPoolSettingsFromFreshModule()).toEqual([
      {
        UserPoolId: "local_pa",
        ClientId: "licensing-local-pa-client",
        endpoint: undefined,
      },
      {
        UserPoolId: "local_licensing",
        ClientId: "licensing-local-client",
        endpoint: undefined,
      },
    ]);
  });
});

describe("signing in", () => {
  it("signs in without sending the password to Cognito (USER_SRP_AUTH)", async () => {
    makeCognitoAcceptThePassword();

    await signIn("staff", "test@example.com", "password");

    expect(mockSetAuthenticationFlowType).toHaveBeenCalledWith("USER_SRP_AUTH");
  });

  it("signs in with the email in lowercase when it is typed with capitals", async () => {
    const { CognitoUser, AuthenticationDetails } =
      await import("amazon-cognito-identity-js");
    makeCognitoAcceptThePassword();

    await signIn("staff", "Jo.Smith@KS.gov", "password");

    expect(vi.mocked(CognitoUser).mock.calls).toEqual([
      [{ Username: "jo.smith@ks.gov", Pool: expect.anything() }],
    ]);
    expect(vi.mocked(AuthenticationDetails).mock.calls).toEqual([
      [{ Username: "jo.smith@ks.gov", Password: "password" }],
    ]);
  });

  it("resolves with the session when Cognito accepts the password", async () => {
    const mockSession = {} as CognitoUserSession;
    makeCognitoAcceptThePassword(mockSession);

    const result = await signIn("staff", "test@example.com", "password");

    expect(result).toEqual({ type: "success", session: mockSession });
  });

  it("asks for a new password, with only the attributes the user may change, when Cognito asks a new user to set one", async () => {
    const attributesFromCognito = {
      phone_number: "+1234567890",
      email_verified: "true",
      email: "test@example.com",
    };
    mockAuthenticateUser.mockImplementation(
      (_: unknown, callbacks: Record<string, Function>) => {
        callbacks.newPasswordRequired({ ...attributesFromCognito });
      },
    );

    const result = await signIn("staff", "test@example.com", "password");

    // Cognito refuses a new password sent with `email` or `email_verified`, which the user cannot change.
    expect(result).toEqual({
      type: "newPasswordRequired",
      user: expect.anything(),
      userAttributes: { phone_number: "+1234567890" },
    });
  });

  it("asks for an authenticator code when Cognito asks for one", async () => {
    mockAuthenticateUser.mockImplementation(
      (_: unknown, callbacks: Record<string, Function>) => {
        callbacks.totpRequired("SOFTWARE_TOKEN_MFA", {});
      },
    );

    const result = await signIn("staff", "test@example.com", "password");

    expect(result).toEqual({ type: "totpRequired", user: expect.anything() });
  });

  it("asks to set up an authenticator app, with the setup key, when Cognito asks the user to set one up", async () => {
    mockAuthenticateUser.mockImplementation(
      (_: unknown, callbacks: Record<string, Function>) => {
        callbacks.mfaSetup("MFA_SETUP", {});
      },
    );
    mockAssociateSoftwareToken.mockImplementation(
      (callbacks: Record<string, Function>) => {
        callbacks.associateSecretCode("JBSWY3DPEHPK3PXP");
      },
    );

    const result = await signIn("staff", "test@example.com", "password");

    expect(result).toEqual({
      type: "totpSetupRequired",
      user: expect.anything(),
      secret: "JBSWY3DPEHPK3PXP",
    });
  });

  it("rejects with Cognito's error when Cognito can't start the authenticator app setup", async () => {
    mockAuthenticateUser.mockImplementation(
      (_: unknown, callbacks: Record<string, Function>) => {
        callbacks.mfaSetup("MFA_SETUP", {});
      },
    );
    mockAssociateSoftwareToken.mockImplementation(
      (callbacks: Record<string, Function>) => {
        callbacks.onFailure(new Error("Invalid session"));
      },
    );

    await expect(
      signIn("staff", "test@example.com", "password"),
    ).rejects.toThrow("Invalid session");
  });

  it("rejects with Cognito's error when Cognito refuses the password", async () => {
    const error = new Error("Incorrect username or password");
    mockAuthenticateUser.mockImplementation(
      (_: unknown, callbacks: Record<string, Function>) => {
        callbacks.onFailure(error);
      },
    );

    await expect(signIn("staff", "test@example.com", "wrong")).rejects.toThrow(
      "Incorrect username or password",
    );
  });
});

// PAs sign in on the PA sign-in page and staff on the staff sign-in page. The browser stores which
// of the two a person last signed in on, so that a person who is signed out is sent back to it.
describe("signing in, and the sign-in page the browser remembers", () => {
  /** Makes the browser refuse to read or write its storage, as a private window can. */
  function makeBrowserBlockStorage() {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("blocked");
    });
  }

  it("signs out the session a staff sign-in stored before signing in on the PA sign-in page", async () => {
    const staffSessionSignOut = vi.fn();
    // The PA user pool is asked for a stored session first and has none; the staff pool has one.
    mockGetCurrentUser
      .mockReturnValueOnce(null)
      .mockReturnValueOnce({ signOut: staffSessionSignOut });
    makeCognitoAcceptThePassword();

    await signIn("pa", "pat@example.com", "password");

    expect(staffSessionSignOut.mock.calls).toEqual([[]]);
  });

  it("remembers the PA sign-in page after a sign-in on it", async () => {
    mockGetCurrentUser.mockReturnValue(null);
    makeCognitoAcceptThePassword();

    await signIn("pa", "pat@example.com", "password");

    expect(lastSignInEntry()).toBe("pa");
  });

  it("answers the staff sign-in page for a browser that has never signed in", () => {
    expect(lastSignInEntry()).toBe("staff");
  });

  it("signs in on the PA sign-in page when the browser blocks storage", async () => {
    makeBrowserBlockStorage();
    mockGetCurrentUser.mockReturnValue(null);
    makeCognitoAcceptThePassword();

    await expect(signIn("pa", "pat@example.com", "password")).resolves.toEqual({
      type: "success",
      session: {},
    });
  });

  it("answers the staff sign-in page when the browser blocks storage", () => {
    makeBrowserBlockStorage();

    expect(lastSignInEntry()).toBe("staff");
  });
});

describe("starting a password reset", () => {
  it("resolves once Cognito has sent the code", async () => {
    mockForgotPassword.mockImplementation(
      (callbacks: Record<string, Function>) => callbacks.onSuccess({}),
    );

    await expect(startPasswordReset("pa", "pat@example.com")).resolves.toBe(
      undefined,
    );
  });

  it("resolves, as for an email with an account, when Cognito says the email has no account", async () => {
    mockForgotPassword.mockImplementation(
      (callbacks: Record<string, Function>) =>
        callbacks.onFailure(makeCognitoError("UserNotFoundException")),
    );

    await expect(startPasswordReset("pa", "nobody@example.com")).resolves.toBe(
      undefined,
    );
  });

  it("asks for the code for the email in lowercase when it is typed with capitals", async () => {
    const { CognitoUser } = await import("amazon-cognito-identity-js");
    mockForgotPassword.mockImplementation(
      (callbacks: Record<string, Function>) => callbacks.onSuccess({}),
    );

    await startPasswordReset("staff", "Jo.Smith@KS.gov");

    expect(vi.mocked(CognitoUser).mock.calls).toEqual([
      [{ Username: "jo.smith@ks.gov", Pool: expect.anything() }],
    ]);
  });

  it("rejects with Cognito's error when Cognito refuses for any other reason", async () => {
    mockForgotPassword.mockImplementation(
      (callbacks: Record<string, Function>) =>
        callbacks.onFailure(makeCognitoError("LimitExceededException")),
    );

    await expect(startPasswordReset("staff", "jo@example.com")).rejects.toThrow(
      "LimitExceededException",
    );
  });
});

describe("setting a new password with the emailed code", () => {
  it("sends the code and the new password, and resolves once Cognito accepts them", async () => {
    mockConfirmPassword.mockImplementation(
      (_: string, __: string, callbacks: Record<string, Function>) =>
        callbacks.onSuccess("SUCCESS"),
    );

    await confirmPasswordReset(
      "pa",
      "pat@example.com",
      "123456",
      "NewPass123!",
    );

    expect(mockConfirmPassword).toHaveBeenCalledWith(
      "123456",
      "NewPass123!",
      expect.anything(),
    );
  });

  it("sets the new password for the email in lowercase when it is typed with capitals", async () => {
    const { CognitoUser } = await import("amazon-cognito-identity-js");
    mockConfirmPassword.mockImplementation(
      (_: string, __: string, callbacks: Record<string, Function>) =>
        callbacks.onSuccess("SUCCESS"),
    );

    await confirmPasswordReset(
      "staff",
      "Jo.Smith@KS.gov",
      "123456",
      "NewPass123!",
    );

    expect(vi.mocked(CognitoUser).mock.calls).toEqual([
      [{ Username: "jo.smith@ks.gov", Pool: expect.anything() }],
    ]);
  });

  it("rejects an email with no account with the error code of a wrong code", async () => {
    mockConfirmPassword.mockImplementation(
      (_: string, __: string, callbacks: Record<string, Function>) =>
        callbacks.onFailure(makeCognitoError("UserNotFoundException")),
    );

    const refusal = await confirmPasswordReset(
      "pa",
      "nobody@example.com",
      "123456",
      "NewPass123!",
    ).catch((error: unknown) => error);

    expect(cognitoErrorCode(refusal)).toBe("CodeMismatchException");
  });

  it("rejects with Cognito's own error code for any other refusal", async () => {
    mockConfirmPassword.mockImplementation(
      (_: string, __: string, callbacks: Record<string, Function>) =>
        callbacks.onFailure(makeCognitoError("ExpiredCodeException")),
    );

    const refusal = await confirmPasswordReset(
      "staff",
      "jo@example.com",
      "123456",
      "NewPass123!",
    ).catch((error: unknown) => error);

    expect(cognitoErrorCode(refusal)).toBe("ExpiredCodeException");
  });
});

describe("creating a PA's account", () => {
  /** Makes Cognito answer the next request to create an account with `error`, or accept it when `error` is undefined. */
  function makeCognitoSignUpAnswerWith(error?: Error) {
    mockSignUp.mockImplementation(
      (
        _email: string,
        _password: string,
        _attributes: unknown,
        _validation: unknown,
        callback: (error?: Error) => void,
      ) => callback(error),
    );
  }

  it("asks Cognito for an account with the email as its email attribute", async () => {
    makeCognitoSignUpAnswerWith();

    await signUp("pat@example.com", "Passw0rd-long");

    expect(mockSignUp.mock.calls).toEqual([
      [
        "pat@example.com",
        "Passw0rd-long",
        [{ data: { Name: "email", Value: "pat@example.com" } }],
        [],
        expect.any(Function),
      ],
    ]);
  });

  it("resolves that a code was sent, and asks for no second code, for a new email", async () => {
    makeCognitoSignUpAnswerWith();

    expect(await signUp("pat@example.com", "Passw0rd-long")).toBe("codeSent");
    expect(mockResendConfirmationCode).not.toHaveBeenCalled();
  });

  it.each([
    ["sends the code again", undefined],
    ["fails to send it again", new Error("LimitExceededException")],
  ])(
    "resolves that a code was sent, as for a new email, for an email that already has an account, when Cognito %s",
    async (_, resendError) => {
      makeCognitoSignUpAnswerWith(makeCognitoError("UsernameExistsException"));
      mockResendConfirmationCode.mockImplementation(
        (callback: (error?: Error) => void) => callback(resendError),
      );

      expect(await signUp("pat@example.com", "Passw0rd-long")).toBe("codeSent");
      expect(mockResendConfirmationCode).toHaveBeenCalledTimes(1);
    },
  );

  // Cognito answers NotAuthorizedException when the PA user pool is set to let only
  // administrators create accounts.
  it("resolves that creating an account is closed when Cognito answers NotAuthorizedException", async () => {
    makeCognitoSignUpAnswerWith(makeCognitoError("NotAuthorizedException"));

    expect(await signUp("pat@example.com", "Passw0rd-long")).toBe("closed");
  });

  it("rejects with Cognito's error for a password Cognito's rules refuse", async () => {
    makeCognitoSignUpAnswerWith(makeCognitoError("InvalidPasswordException"));

    await expect(signUp("pat@example.com", "short")).rejects.toThrow(
      "InvalidPasswordException",
    );
  });
});

describe("confirming a new account's email with the emailed code", () => {
  /** Makes Cognito answer the next confirmation with `error`, or accept the code when `error` is undefined. */
  function makeCognitoConfirmationAnswerWith(error?: Error) {
    mockConfirmRegistration.mockImplementation(
      (_code: string, _force: boolean, callback: (error?: Error) => void) =>
        callback(error),
    );
  }

  it("sends the code and resolves once Cognito accepts it", async () => {
    makeCognitoConfirmationAnswerWith();

    await confirmSignUp("pat@example.com", "123456");

    expect(mockConfirmRegistration).toHaveBeenCalledWith(
      "123456",
      false,
      expect.any(Function),
    );
  });

  it.each(["ExpiredCodeException", "LimitExceededException"])(
    "rejects with %s when Cognito answers it",
    async (code) => {
      makeCognitoConfirmationAnswerWith(makeCognitoError(code));

      const refusal = await confirmSignUp("pat@example.com", "123456").catch(
        (error: unknown) => error,
      );

      expect(cognitoErrorCode(refusal)).toBe(code);
    },
  );

  it.each([
    "CodeMismatchException",
    "NotAuthorizedException",
    "UserNotFoundException",
  ])(
    "rejects with the error code of a wrong code when Cognito answers %s, so an account already confirmed, or none, looks the same",
    async (code) => {
      makeCognitoConfirmationAnswerWith(makeCognitoError(code));

      const refusal = await confirmSignUp("pat@example.com", "123456").catch(
        (error: unknown) => error,
      );

      expect(cognitoErrorCode(refusal)).toBe("CodeMismatchException");
    },
  );
});

describe("sending the email confirmation code again", () => {
  it.each([
    ["sends the code", undefined],
    ["refuses to send the code", new Error("LimitExceededException")],
  ])("resolves when Cognito %s", async (_cognitoAnswer, error) => {
    mockResendConfirmationCode.mockImplementation(
      (callback: (error?: Error) => void) => callback(error),
    );

    await expect(resendSignUpCode("pat@example.com")).resolves.toBe(undefined);
  });
});

describe("reading the code of a Cognito error", () => {
  it("returns the code of a Cognito error", () => {
    expect(cognitoErrorCode(makeCognitoError("CodeMismatchException"))).toBe(
      "CodeMismatchException",
    );
  });

  it("returns undefined for a value that is not an Error", () => {
    expect(cognitoErrorCode("network down")).toBeUndefined();
  });
});

describe("setting a new user's first password", () => {
  it("resolves with the session when Cognito accepts the new password", async () => {
    const mockSession = {} as CognitoUserSession;
    const mockUser = {
      completeNewPasswordChallenge: vi
        .fn()
        .mockImplementation(
          (_: unknown, __: unknown, callbacks: Record<string, Function>) => {
            callbacks.onSuccess(mockSession);
          },
        ),
    };

    const result = await completeNewPassword(
      mockUser as never,
      "NewPass123!",
      {},
    );

    expect(result).toEqual({ type: "success", session: mockSession });
  });

  it("asks for an authenticator code when Cognito asks for one after the new password", async () => {
    const mockUser = {
      completeNewPasswordChallenge: vi
        .fn()
        .mockImplementation(
          (_: unknown, __: unknown, callbacks: Record<string, Function>) => {
            callbacks.totpRequired("SOFTWARE_TOKEN_MFA", {});
          },
        ),
    };

    const result = await completeNewPassword(
      mockUser as never,
      "NewPass123!",
      {},
    );

    expect(result).toEqual({ type: "totpRequired", user: mockUser });
  });

  it("rejects with Cognito's error when Cognito refuses the new password", async () => {
    const error = new Error("Password does not conform to policy");
    const mockUser = {
      completeNewPasswordChallenge: vi
        .fn()
        .mockImplementation(
          (_: unknown, __: unknown, callbacks: Record<string, Function>) => {
            callbacks.onFailure(error);
          },
        ),
    };

    await expect(
      completeNewPassword(mockUser as never, "weak", {}),
    ).rejects.toThrow("Password does not conform to policy");
  });
});

describe("finishing the authenticator app setup", () => {
  it('sends the app\'s first code to Cognito, naming the device "Authenticator app", and resolves with the session', async () => {
    const mockSession = {} as CognitoUserSession;
    const verifySoftwareToken = vi
      .fn()
      .mockImplementation(
        (_: string, __: string, callbacks: Record<string, Function>) => {
          callbacks.onSuccess(mockSession);
        },
      );

    const result = await verifyTotpSetup(
      { verifySoftwareToken } as never,
      "123456",
    );

    expect(result).toBe(mockSession);
    expect(verifySoftwareToken.mock.calls).toEqual([
      ["123456", "Authenticator app", expect.anything()],
    ]);
  });

  it("rejects with Cognito's error when the code is wrong", async () => {
    const verifySoftwareToken = vi
      .fn()
      .mockImplementation(
        (_: string, __: string, callbacks: Record<string, Function>) => {
          callbacks.onFailure(new Error("Code mismatch"));
        },
      );

    await expect(
      verifyTotpSetup({ verifySoftwareToken } as never, "000000"),
    ).rejects.toThrow("Code mismatch");
  });
});

describe("answering with the authenticator app's code at sign-in", () => {
  it("sends the authenticator app's code to Cognito, and resolves with the session", async () => {
    const mockSession = {} as CognitoUserSession;
    const sendMFACode = vi
      .fn()
      .mockImplementation((_: string, callbacks: Record<string, Function>) => {
        callbacks.onSuccess(mockSession);
      });

    const result = await answerTotp({ sendMFACode } as never, "123456");

    expect(result).toBe(mockSession);
    // "SOFTWARE_TOKEN_MFA" tells Cognito the code comes from an authenticator app.
    expect(sendMFACode.mock.calls).toEqual([
      ["123456", expect.anything(), "SOFTWARE_TOKEN_MFA"],
    ]);
  });

  it("rejects with Cognito's error when the code is wrong", async () => {
    const sendMFACode = vi
      .fn()
      .mockImplementation((_: string, callbacks: Record<string, Function>) => {
        callbacks.onFailure(new Error("Code mismatch"));
      });

    await expect(
      answerTotp({ sendMFACode } as never, "000000"),
    ).rejects.toThrow("Code mismatch");
  });
});

describe("the address an authenticator app reads from the setup QR code", () => {
  it('holds the setup key, and names the account "PA Compact Data System" and the email', () => {
    expect(
      buildAuthenticatorEnrolmentUri("kim@example.com", "JBSWY3DPEHPK3PXP"),
    ).toBe(
      "otpauth://totp/PA%20Compact%20Data%20System%3Akim%40example.com" +
        "?secret=JBSWY3DPEHPK3PXP&issuer=PA%20Compact%20Data%20System",
    );
  });
});

describe("isSessionExpired", () => {
  it("is true for a NotAuthorizedException whose message says the session is invalid", () => {
    const err = Object.assign(
      new Error("Invalid session for the user, session is expired."),
      { code: "NotAuthorizedException" },
    );
    expect(isSessionExpired(err)).toBe(true);
  });

  it("is false for the NotAuthorizedException Cognito gives a wrong password", () => {
    const err = Object.assign(new Error("Incorrect username or password."), {
      code: "NotAuthorizedException",
    });
    expect(isSessionExpired(err)).toBe(false);
  });

  it("is false for another Cognito error and for a value that is not an Error", () => {
    const mismatch = Object.assign(new Error("Code mismatch"), {
      code: "CodeMismatchException",
    });
    expect(isSessionExpired(mismatch)).toBe(false);
    expect(isSessionExpired("network down")).toBe(false);
  });
});

describe("signing out", () => {
  it("asks Cognito to revoke the session, and resolves once it has", async () => {
    const userSignOut = vi.fn((callback: (error?: unknown) => void) =>
      callback(),
    );
    mockGetCurrentUser.mockReturnValue({ signOut: userSignOut });

    await signOut();

    expect(userSignOut.mock.calls).toEqual([[expect.any(Function)]]);
  });

  it("clears the stored session anyway when revoking it fails", async () => {
    const userSignOut = vi.fn((callback?: (error?: unknown) => void) =>
      callback?.(new Error("Network error")),
    );
    mockGetCurrentUser.mockReturnValue({ signOut: userSignOut });

    await signOut();

    // The first call asks Cognito to revoke the session. The second, with no callback, only
    // clears the session stored in the browser.
    expect(userSignOut.mock.calls).toEqual([[expect.any(Function)], []]);
  });

  it("resolves when no one is signed in", async () => {
    mockGetCurrentUser.mockReturnValue(null);

    await expect(signOut()).resolves.toBe(undefined);
  });
});

describe("reading the session stored in the browser", () => {
  it("returns null when no one is signed in", async () => {
    mockGetCurrentUser.mockReturnValue(null);

    const result = await getCurrentSession();

    expect(result).toBeNull();
  });

  it("returns the session when it is valid", async () => {
    const mockSession = { isValid: () => true } as CognitoUserSession;
    mockGetCurrentUser.mockReturnValue({
      getSession: vi
        .fn()
        .mockImplementation((callback: Function) =>
          callback(null, mockSession),
        ),
    });

    const result = await getCurrentSession();

    expect(result).toBe(mockSession);
  });

  it("returns null when the session is not valid", async () => {
    const mockSession = { isValid: () => false } as CognitoUserSession;
    mockGetCurrentUser.mockReturnValue({
      getSession: vi
        .fn()
        .mockImplementation((callback: Function) =>
          callback(null, mockSession),
        ),
    });

    const result = await getCurrentSession();

    expect(result).toBeNull();
  });

  it("returns null when Cognito can't load the session", async () => {
    mockGetCurrentUser.mockReturnValue({
      getSession: vi
        .fn()
        .mockImplementation((callback: Function) =>
          callback(new Error("Session expired"), null),
        ),
    });

    const result = await getCurrentSession();

    expect(result).toBeNull();
  });
});

describe("changing the signed-in user's password", () => {
  /**
   * Makes the signed-in Cognito user, and returns it. Loading its session fails with
   * `sessionError`, and changing its password fails with `changeError`; each succeeds when null.
   */
  function makeSignedInCognitoUser(
    sessionError: Error | null,
    changeError: Error | null = null,
  ) {
    const user = {
      getSession: vi.fn((callback: Function) => callback(sessionError, {})),
      changePassword: vi.fn(
        (current: string, next: string, callback: Function) =>
          callback(changeError, changeError ? undefined : "SUCCESS"),
      ),
    };
    mockGetCurrentUser.mockReturnValue(user);
    return user;
  }

  it("loads the session, then changes the password with the current one", async () => {
    const user = makeSignedInCognitoUser(null);

    await expect(
      changePassword("OldPassw0rd!", "NewPassw0rd!"),
    ).resolves.toBeUndefined();

    expect(user.getSession).toHaveBeenCalledBefore(user.changePassword);
    expect(user.changePassword.mock.calls).toEqual([
      ["OldPassw0rd!", "NewPassw0rd!", expect.any(Function)],
    ]);
  });

  it("rejects with Cognito's error when Cognito refuses the change", async () => {
    makeSignedInCognitoUser(null, makeCognitoError("NotAuthorizedException"));

    await expect(
      changePassword("WrongPassw0rd!", "NewPassw0rd!"),
    ).rejects.toEqual(makeCognitoError("NotAuthorizedException"));
  });

  it("rejects without changing anything when the session can't be loaded", async () => {
    const user = makeSignedInCognitoUser(new Error("Session expired"));

    await expect(
      changePassword("OldPassw0rd!", "NewPassw0rd!"),
    ).rejects.toThrow("Session expired");
    expect(user.changePassword).not.toHaveBeenCalled();
  });

  it("rejects when no one is signed in", async () => {
    mockGetCurrentUser.mockReturnValue(null);

    await expect(
      changePassword("OldPassw0rd!", "NewPassw0rd!"),
    ).rejects.toThrow("Not signed in");
  });
});
