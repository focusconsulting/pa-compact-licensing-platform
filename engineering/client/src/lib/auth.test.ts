/* eslint-disable max-classes-per-file -- one mock class per SDK constructor */
import { describe, it, expect, vi, beforeEach } from "vitest";
import type { CognitoUserSession } from "amazon-cognito-identity-js";

import {
  signIn,
  completeNewPassword,
  verifyTotpSetup,
  answerTotp,
  totpUri,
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

function cognitoError(code: string): Error {
  return Object.assign(new Error(code), { code });
}

describe("user pools", () => {
  // The pools are created once per module, so each case loads a fresh copy.
  async function userPoolConfigsFromFreshModule() {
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

  it("gives PAs and staff each their own pool, under NEXT_PUBLIC_COGNITO_ENDPOINT_URL when it is set", async () => {
    vi.stubEnv("NEXT_PUBLIC_COGNITO_ENDPOINT_URL", "http://localhost:9229");

    expect(await userPoolConfigsFromFreshModule()).toEqual([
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

  it("creates the pools with no endpoint, so the SDK calls Cognito itself, when the variable is empty", async () => {
    vi.stubEnv("NEXT_PUBLIC_COGNITO_ENDPOINT_URL", "");

    const configs = await userPoolConfigsFromFreshModule();

    expect(configs.map((config) => config.endpoint)).toEqual([
      undefined,
      undefined,
    ]);
  });
});

describe("signIn", () => {
  it("signs in without sending the password to Cognito (USER_SRP_AUTH)", async () => {
    mockAuthenticateUser.mockImplementation(
      (_: unknown, callbacks: Record<string, Function>) => {
        callbacks.onSuccess({});
      },
    );

    await signIn("staff", "test@example.com", "password");

    expect(mockSetAuthenticationFlowType).toHaveBeenCalledWith("USER_SRP_AUTH");
  });

  it("signs in with the email in lowercase when it is typed with capitals", async () => {
    const { CognitoUser, AuthenticationDetails } =
      await import("amazon-cognito-identity-js");
    mockAuthenticateUser.mockImplementation(
      (_: unknown, callbacks: Record<string, Function>) => {
        callbacks.onSuccess({});
      },
    );

    await signIn("staff", "Jo.Smith@KS.gov", "password");

    expect(vi.mocked(CognitoUser).mock.calls[0][0].Username).toBe(
      "jo.smith@ks.gov",
    );
    expect(vi.mocked(AuthenticationDetails).mock.calls[0][0]).toEqual({
      Username: "jo.smith@ks.gov",
      Password: "password",
    });
  });

  it("resolves with success on successful authentication", async () => {
    const mockSession = {} as CognitoUserSession;
    mockAuthenticateUser.mockImplementation(
      (_: unknown, callbacks: Record<string, Function>) => {
        callbacks.onSuccess(mockSession);
      },
    );

    const result = await signIn("staff", "test@example.com", "password");

    expect(result).toEqual({ type: "success", session: mockSession });
  });

  it("resolves with newPasswordRequired and only the attributes the user may change", async () => {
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

  it("resolves with totpRequired when Cognito asks for a code", async () => {
    mockAuthenticateUser.mockImplementation(
      (_: unknown, callbacks: Record<string, Function>) => {
        callbacks.totpRequired("SOFTWARE_TOKEN_MFA", {});
      },
    );

    const result = await signIn("staff", "test@example.com", "password");

    expect(result).toEqual({ type: "totpRequired", user: expect.anything() });
  });

  it("enrols an authenticator app when Cognito asks for MFA setup", async () => {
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

  it("rejects when the authenticator app cannot be associated", async () => {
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

  it("rejects when authentication fails", async () => {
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

describe("signIn, and the entry it remembers", () => {
  it("signs the other entry's stored session out first, and remembers the entry for the next visit", async () => {
    const otherSessionSignOut = vi.fn();
    mockGetCurrentUser.mockReturnValue({ signOut: otherSessionSignOut });
    mockAuthenticateUser.mockImplementation(
      (_: unknown, callbacks: Record<string, Function>) => {
        callbacks.onSuccess({});
      },
    );

    await signIn("pa", "pat@example.com", "password");

    expect(otherSessionSignOut).toHaveBeenCalledWith();
    expect(lastSignInEntry()).toBe("pa");
  });

  it("is staff for a browser that has never signed in", () => {
    expect(lastSignInEntry()).toBe("staff");
  });

  it("is staff, and signing in still works, when the browser blocks storage", async () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    mockGetCurrentUser.mockReturnValue(null);
    mockAuthenticateUser.mockImplementation(
      (_: unknown, callbacks: Record<string, Function>) => {
        callbacks.onSuccess({});
      },
    );

    await expect(signIn("pa", "pat@example.com", "password")).resolves.toEqual({
      type: "success",
      session: {},
    });
    expect(lastSignInEntry()).toBe("staff");
  });
});

describe("startPasswordReset", () => {
  it("resolves once Cognito has sent the code", async () => {
    mockForgotPassword.mockImplementation(
      (callbacks: Record<string, Function>) => callbacks.onSuccess({}),
    );

    await expect(startPasswordReset("pa", "pat@example.com")).resolves.toBe(
      undefined,
    );
  });

  it("resolves the same way for an email with no account", async () => {
    mockForgotPassword.mockImplementation(
      (callbacks: Record<string, Function>) =>
        callbacks.onFailure(cognitoError("UserNotFoundException")),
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

    expect(vi.mocked(CognitoUser).mock.calls[0][0].Username).toBe(
      "jo.smith@ks.gov",
    );
  });

  it("rejects when Cognito refuses for any other reason", async () => {
    mockForgotPassword.mockImplementation(
      (callbacks: Record<string, Function>) =>
        callbacks.onFailure(cognitoError("LimitExceededException")),
    );

    await expect(startPasswordReset("staff", "jo@example.com")).rejects.toThrow(
      "LimitExceededException",
    );
  });
});

describe("confirmPasswordReset", () => {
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

    expect(vi.mocked(CognitoUser).mock.calls[0][0].Username).toBe(
      "jo.smith@ks.gov",
    );
  });

  it("refuses an email with no account as it refuses a wrong code", async () => {
    mockConfirmPassword.mockImplementation(
      (_: string, __: string, callbacks: Record<string, Function>) =>
        callbacks.onFailure(cognitoError("UserNotFoundException")),
    );

    const refusal = await confirmPasswordReset(
      "pa",
      "nobody@example.com",
      "123456",
      "NewPass123!",
    ).catch((error: unknown) => error);

    expect(cognitoErrorCode(refusal)).toBe("CodeMismatchException");
  });

  it("passes on any other refusal", async () => {
    mockConfirmPassword.mockImplementation(
      (_: string, __: string, callbacks: Record<string, Function>) =>
        callbacks.onFailure(cognitoError("ExpiredCodeException")),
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

describe("signUp", () => {
  /** Makes the pool's sign-up call answer with `error`, or succeed when it is undefined. */
  function signUpAnswers(error?: Error) {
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

  it("creates the account with the email as its email attribute, and resolves that a code was sent", async () => {
    signUpAnswers();

    expect(await signUp("pat@example.com", "Passw0rd-long")).toBe("codeSent");
    expect(mockSignUp).toHaveBeenCalledWith(
      "pat@example.com",
      "Passw0rd-long",
      [{ data: { Name: "email", Value: "pat@example.com" } }],
      [],
      expect.any(Function),
    );
    expect(mockResendConfirmationCode).not.toHaveBeenCalled();
  });

  it.each([
    ["sends the code again", undefined],
    ["fails to send it again", new Error("LimitExceededException")],
  ])(
    "resolves that a code was sent, as for a new email, for an email that already has an account, when Cognito %s",
    async (_, resendError) => {
      signUpAnswers(cognitoError("UsernameExistsException"));
      mockResendConfirmationCode.mockImplementation(
        (callback: (error?: Error) => void) => callback(resendError),
      );

      expect(await signUp("pat@example.com", "Passw0rd-long")).toBe("codeSent");
      expect(mockResendConfirmationCode).toHaveBeenCalledTimes(1);
    },
  );

  it("resolves closed where only an administrator may create accounts", async () => {
    signUpAnswers(cognitoError("NotAuthorizedException"));

    expect(await signUp("pat@example.com", "Passw0rd-long")).toBe("closed");
  });

  it("rejects a password Cognito's rules refuse", async () => {
    signUpAnswers(cognitoError("InvalidPasswordException"));

    await expect(signUp("pat@example.com", "short")).rejects.toThrow(
      "InvalidPasswordException",
    );
  });
});

describe("confirmSignUp", () => {
  function confirmationAnswers(error?: Error) {
    mockConfirmRegistration.mockImplementation(
      (_code: string, _force: boolean, callback: (error?: Error) => void) =>
        callback(error),
    );
  }

  it("sends the code and resolves once Cognito accepts it", async () => {
    confirmationAnswers();

    await confirmSignUp("pat@example.com", "123456");

    expect(mockConfirmRegistration).toHaveBeenCalledWith(
      "123456",
      false,
      expect.any(Function),
    );
  });

  it.each(["ExpiredCodeException", "LimitExceededException"])(
    "passes on %s",
    async (code) => {
      confirmationAnswers(cognitoError(code));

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
    "reports %s as a wrong code, so an account already confirmed, or none, looks the same",
    async (code) => {
      confirmationAnswers(cognitoError(code));

      const refusal = await confirmSignUp("pat@example.com", "123456").catch(
        (error: unknown) => error,
      );

      expect(cognitoErrorCode(refusal)).toBe("CodeMismatchException");
    },
  );
});

describe("resendSignUpCode", () => {
  it.each([
    ["sends it", undefined],
    ["refuses", new Error("LimitExceededException")],
  ])("resolves when Cognito %s", async (_, error) => {
    mockResendConfirmationCode.mockImplementation(
      (callback: (error?: Error) => void) => callback(error),
    );

    await expect(resendSignUpCode("pat@example.com")).resolves.toBe(undefined);
  });
});

describe("cognitoErrorCode", () => {
  it("is the code of a Cognito error, and undefined for a value that is not an Error", () => {
    expect(cognitoErrorCode(cognitoError("CodeMismatchException"))).toBe(
      "CodeMismatchException",
    );
    expect(cognitoErrorCode("network down")).toBeUndefined();
  });
});

describe("completeNewPassword", () => {
  it("resolves with session on success", async () => {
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

  it("resolves with totpRequired when Cognito asks for a code after the new password", async () => {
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

  it("rejects when Cognito refuses the new password", async () => {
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

describe("verifyTotpSetup", () => {
  it("verifies the first code and resolves with the session", async () => {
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
    expect(verifySoftwareToken).toHaveBeenCalledWith(
      "123456",
      "Authenticator app",
      expect.anything(),
    );
  });

  it("rejects a wrong code", async () => {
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

describe("answerTotp", () => {
  it("sends the code as a software token answer", async () => {
    const mockSession = {} as CognitoUserSession;
    const sendMFACode = vi
      .fn()
      .mockImplementation((_: string, callbacks: Record<string, Function>) => {
        callbacks.onSuccess(mockSession);
      });

    const result = await answerTotp({ sendMFACode } as never, "123456");

    expect(result).toBe(mockSession);
    expect(sendMFACode).toHaveBeenCalledWith(
      "123456",
      expect.anything(),
      "SOFTWARE_TOKEN_MFA",
    );
  });

  it("rejects a wrong code", async () => {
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

describe("totpUri", () => {
  it("labels the account with the issuer and email", () => {
    expect(totpUri("kim@example.com", "JBSWY3DPEHPK3PXP")).toBe(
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

describe("signOut", () => {
  it("asks Cognito to revoke the session, and resolves once it has", async () => {
    const userSignOut = vi.fn((callback: (error?: unknown) => void) =>
      callback(),
    );
    mockGetCurrentUser.mockReturnValue({ signOut: userSignOut });

    await signOut();

    expect(userSignOut).toHaveBeenCalledTimes(1);
    expect(userSignOut).toHaveBeenCalledWith(expect.any(Function));
  });

  it("clears the stored session anyway when revoking it fails", async () => {
    const userSignOut = vi.fn((callback?: (error?: unknown) => void) =>
      callback?.(new Error("Network error")),
    );
    mockGetCurrentUser.mockReturnValue({ signOut: userSignOut });

    await signOut();

    expect(userSignOut.mock.calls).toEqual([[expect.any(Function)], []]);
  });

  it("resolves when there is no current user", async () => {
    mockGetCurrentUser.mockReturnValue(null);

    await expect(signOut()).resolves.toBe(undefined);
  });
});

describe("getCurrentSession", () => {
  it("returns null when there is no current user", async () => {
    mockGetCurrentUser.mockReturnValue(null);

    const result = await getCurrentSession();

    expect(result).toBeNull();
  });

  it("returns a valid session", async () => {
    const mockSession = { isValid: () => true } as CognitoUserSession;
    mockGetCurrentUser.mockReturnValue({
      getSession: vi
        .fn()
        .mockImplementation((cb: Function) => cb(null, mockSession)),
    });

    const result = await getCurrentSession();

    expect(result).toBe(mockSession);
  });

  it("returns null when the session is invalid", async () => {
    const mockSession = { isValid: () => false } as CognitoUserSession;
    mockGetCurrentUser.mockReturnValue({
      getSession: vi
        .fn()
        .mockImplementation((cb: Function) => cb(null, mockSession)),
    });

    const result = await getCurrentSession();

    expect(result).toBeNull();
  });

  it("returns null when getSession returns an error", async () => {
    mockGetCurrentUser.mockReturnValue({
      getSession: vi
        .fn()
        .mockImplementation((cb: Function) =>
          cb(new Error("Session expired"), null),
        ),
    });

    const result = await getCurrentSession();

    expect(result).toBeNull();
  });
});

describe("changePassword", () => {
  function signedInUser(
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
    const user = signedInUser(null);

    await expect(
      changePassword("OldPassw0rd!", "NewPassw0rd!"),
    ).resolves.toBeUndefined();

    expect(user.getSession).toHaveBeenCalledBefore(user.changePassword);
    expect(user.changePassword).toHaveBeenCalledWith(
      "OldPassw0rd!",
      "NewPassw0rd!",
      expect.any(Function),
    );
  });

  it("rejects with Cognito's error when Cognito refuses the change", async () => {
    signedInUser(null, cognitoError("NotAuthorizedException"));

    await expect(
      changePassword("WrongPassw0rd!", "NewPassw0rd!"),
    ).rejects.toMatchObject({ code: "NotAuthorizedException" });
  });

  it("rejects without changing anything when the session can't be loaded", async () => {
    const user = signedInUser(new Error("Session expired"));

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
