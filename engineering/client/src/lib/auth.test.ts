/* eslint-disable max-classes-per-file -- one mock class per SDK constructor */
import { describe, it, expect, vi, beforeEach } from "vitest";
import type { CognitoUserSession } from "amazon-cognito-identity-js";

import {
  signIn,
  completeNewPassword,
  signOut,
  getCurrentSession,
} from "./auth";

const mockGetCurrentUser = vi.hoisted(() => vi.fn());
const mockAuthenticateUser = vi.hoisted(() => vi.fn());
const mockCompleteNewPasswordChallenge = vi.hoisted(() => vi.fn());
const mockSetAuthenticationFlowType = vi.hoisted(() => vi.fn());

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

/** Makes Cognito accept the password and answer with `session`. */
function makeCognitoAcceptThePassword(
  session: CognitoUserSession = {} as CognitoUserSession,
) {
  mockAuthenticateUser.mockImplementation(
    (_: unknown, callbacks: Record<string, Function>) => {
      callbacks.onSuccess(session);
    },
  );
}

describe("signIn", () => {
  it("uses the USER_SRP_AUTH flow when no auth flow is configured", async () => {
    vi.stubEnv("NEXT_PUBLIC_COGNITO_AUTH_FLOW", "");
    mockAuthenticateUser.mockImplementation(
      (_: unknown, callbacks: Record<string, Function>) => {
        callbacks.onSuccess({});
      },
    );

    await signIn("test@example.com", "password");

    expect(mockSetAuthenticationFlowType).toHaveBeenCalledWith("USER_SRP_AUTH");
    vi.unstubAllEnvs();
  });

  it("uses the auth flow in NEXT_PUBLIC_COGNITO_AUTH_FLOW when it is set", async () => {
    vi.stubEnv("NEXT_PUBLIC_COGNITO_AUTH_FLOW", "USER_PASSWORD_AUTH");
    mockAuthenticateUser.mockImplementation(
      (_: unknown, callbacks: Record<string, Function>) => {
        callbacks.onSuccess({});
      },
    );

    await signIn("test@example.com", "password");

    expect(mockSetAuthenticationFlowType).toHaveBeenCalledWith(
      "USER_PASSWORD_AUTH",
    );
    vi.unstubAllEnvs();
  });

  it("resolves with the session when Cognito accepts the password", async () => {
    const mockSession = {} as CognitoUserSession;
    makeCognitoAcceptThePassword(mockSession);

    const result = await signIn("test@example.com", "password");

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

    const result = await signIn("test@example.com", "password");

    // Cognito refuses a new password sent with `email` or `email_verified`, which the user cannot change.
    expect(result).toEqual({
      type: "newPasswordRequired",
      user: expect.anything(),
      userAttributes: { phone_number: "+1234567890" },
    });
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

    expect(result).toBe(mockSession);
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
