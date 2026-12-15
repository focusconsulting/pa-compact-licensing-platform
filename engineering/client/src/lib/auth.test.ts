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
} from "./auth";

const mockGetCurrentUser = vi.hoisted(() => vi.fn());
const mockAuthenticateUser = vi.hoisted(() => vi.fn());
const mockCompleteNewPasswordChallenge = vi.hoisted(() => vi.fn());
const mockSetAuthenticationFlowType = vi.hoisted(() => vi.fn());
const mockAssociateSoftwareToken = vi.hoisted(() => vi.fn());

vi.mock("amazon-cognito-identity-js", () => ({
  CognitoUserPool: vi.fn(
    class {
      getCurrentUser = mockGetCurrentUser;
    },
  ),
  CognitoUser: vi.fn(
    class {
      authenticateUser = mockAuthenticateUser;

      setAuthenticationFlowType = mockSetAuthenticationFlowType;

      completeNewPasswordChallenge = mockCompleteNewPasswordChallenge;

      associateSoftwareToken = mockAssociateSoftwareToken;

      signOut = vi.fn();
    },
  ),
  AuthenticationDetails: vi.fn(),
}));

beforeEach(() => {
  vi.clearAllMocks();
});

describe("user pool", () => {
  // The pool is created once per module, so each case loads a fresh copy.
  async function userPoolConfigFromFreshModule() {
    vi.resetModules();
    const { CognitoUserPool } = await import("amazon-cognito-identity-js");
    const auth = await import("./auth");
    auth.signOut();
    return vi.mocked(CognitoUserPool).mock.calls[0][0];
  }

  it("is created with NEXT_PUBLIC_COGNITO_ENDPOINT_URL when it is set", async () => {
    vi.stubEnv("NEXT_PUBLIC_COGNITO_ENDPOINT_URL", "http://localhost:9229");

    expect((await userPoolConfigFromFreshModule()).endpoint).toBe(
      "http://localhost:9229",
    );
    vi.unstubAllEnvs();
  });

  it("is created with no endpoint when the variable is empty", async () => {
    vi.stubEnv("NEXT_PUBLIC_COGNITO_ENDPOINT_URL", "");

    expect((await userPoolConfigFromFreshModule()).endpoint).toBeUndefined();
    vi.unstubAllEnvs();
  });
});

describe("signIn", () => {
  it("signs in without sending the password to Cognito (USER_SRP_AUTH)", async () => {
    mockAuthenticateUser.mockImplementation(
      (_: unknown, callbacks: Record<string, Function>) => {
        callbacks.onSuccess({});
      },
    );

    await signIn("test@example.com", "password");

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

    await signIn("Jo.Smith@KS.gov", "password");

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

    const result = await signIn("test@example.com", "password");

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

    const result = await signIn("test@example.com", "password");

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

    const result = await signIn("test@example.com", "password");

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

    const result = await signIn("test@example.com", "password");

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

    await expect(signIn("test@example.com", "password")).rejects.toThrow(
      "Invalid session",
    );
  });

  it("rejects when authentication fails", async () => {
    const error = new Error("Incorrect username or password");
    mockAuthenticateUser.mockImplementation(
      (_: unknown, callbacks: Record<string, Function>) => {
        callbacks.onFailure(error);
      },
    );

    await expect(signIn("test@example.com", "wrong")).rejects.toThrow(
      "Incorrect username or password",
    );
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
  it("is true for Cognito's NotAuthorizedException", () => {
    const err = Object.assign(new Error("Invalid session for the user."), {
      code: "NotAuthorizedException",
    });
    expect(isSessionExpired(err)).toBe(true);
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
  it("calls signOut on the current user", () => {
    const mockUserSignOut = vi.fn();
    mockGetCurrentUser.mockReturnValue({ signOut: mockUserSignOut });

    signOut();

    expect(mockUserSignOut).toHaveBeenCalled();
  });

  it("does not throw when there is no current user", () => {
    mockGetCurrentUser.mockReturnValue(null);

    expect(() => signOut()).not.toThrow();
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
