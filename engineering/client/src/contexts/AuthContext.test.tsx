import { describe, it, expect, vi, beforeEach } from "vitest";
import { renderHook, act, waitFor } from "@testing-library/react";
import type { CognitoUserSession } from "amazon-cognito-identity-js";

import * as authLib from "src/lib/auth";
import { AuthProvider, useAuth } from "./AuthContext";

vi.mock("src/lib/auth");

/** Makes a Cognito session whose ID token is `token` and names `email` as the user's email. */
function makeSession(token: string, email: string): CognitoUserSession {
  return {
    getIdToken: () => ({
      getJwtToken: () => token,
      payload: { email },
    }),
  } as unknown as CognitoUserSession;
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe("the sign-in state shared with every page", () => {
  it("is loading until the stored session has been read", () => {
    vi.mocked(authLib.getCurrentSession).mockResolvedValue(null);

    const { result } = renderHook(() => useAuth(), { wrapper: AuthProvider });

    expect(result.current.isLoading).toBe(true);
  });

  it("holds the stored session's token and email once it has been read", async () => {
    vi.mocked(authLib.getCurrentSession).mockResolvedValue(
      makeSession("restored-token", "user@example.com"),
    );

    const { result } = renderHook(() => useAuth(), { wrapper: AuthProvider });

    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(result.current).toMatchObject({
      idToken: "restored-token",
      email: "user@example.com",
    });
  });

  it("holds no token or email when there is no stored session", async () => {
    vi.mocked(authLib.getCurrentSession).mockResolvedValue(null);

    const { result } = renderHook(() => useAuth(), { wrapper: AuthProvider });

    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(result.current).toMatchObject({ idToken: null, email: null });
  });

  it("holds no token when reading the stored session throws", async () => {
    vi.mocked(authLib.getCurrentSession).mockRejectedValue(
      new Error("Network error"),
    );

    const { result } = renderHook(() => useAuth(), { wrapper: AuthProvider });

    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(result.current.idToken).toBeNull();
  });

  it("holds the new session's token and email after a sign-in succeeds", async () => {
    vi.mocked(authLib.getCurrentSession).mockResolvedValue(null);
    vi.mocked(authLib.signIn).mockResolvedValue({
      type: "success",
      session: makeSession("new-token", "user@example.com"),
    });

    const { result } = renderHook(() => useAuth(), { wrapper: AuthProvider });
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    await act(async () => {
      await result.current.signIn("staff", "user@example.com", "password");
    });

    expect(result.current).toMatchObject({
      idToken: "new-token",
      email: "user@example.com",
    });
  });

  it("holds no token when Cognito asks a new user to set a password at sign-in", async () => {
    vi.mocked(authLib.getCurrentSession).mockResolvedValue(null);
    vi.mocked(authLib.signIn).mockResolvedValue({
      type: "newPasswordRequired",
      user: {} as never,
      userAttributes: {},
    });

    const { result } = renderHook(() => useAuth(), { wrapper: AuthProvider });
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    await act(async () => {
      await result.current.signIn("staff", "user@example.com", "password");
    });

    expect(result.current.idToken).toBeNull();
  });

  it("holds the new session's token after Cognito accepts a new user's password", async () => {
    vi.mocked(authLib.getCurrentSession).mockResolvedValue(null);
    vi.mocked(authLib.completeNewPassword).mockResolvedValue({
      type: "success",
      session: makeSession("final-token", "user@example.com"),
    });

    const { result } = renderHook(() => useAuth(), { wrapper: AuthProvider });
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    await act(async () => {
      await result.current.completeNewPassword({} as never, "NewPass123!", {});
    });

    expect(result.current.idToken).toBe("final-token");
  });

  it("holds no token after a new password when an authenticator app is still to be set up", async () => {
    vi.mocked(authLib.getCurrentSession).mockResolvedValue(null);
    vi.mocked(authLib.completeNewPassword).mockResolvedValue({
      type: "totpSetupRequired",
      user: {} as never,
      secret: "JBSWY3DPEHPK3PXP",
    });

    const { result } = renderHook(() => useAuth(), { wrapper: AuthProvider });
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    await act(async () => {
      await result.current.completeNewPassword({} as never, "NewPass123!", {});
    });

    expect(result.current.idToken).toBeNull();
  });

  it("holds the new session's token after the authenticator app setup is finished", async () => {
    vi.mocked(authLib.getCurrentSession).mockResolvedValue(null);
    vi.mocked(authLib.verifyTotpSetup).mockResolvedValue(
      makeSession("enrolled-token", "user@example.com"),
    );

    const { result } = renderHook(() => useAuth(), { wrapper: AuthProvider });
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    await act(async () => {
      await result.current.verifyTotpSetup({} as never, "123456");
    });

    expect(result.current.idToken).toBe("enrolled-token");
  });

  it("holds the new session's token after Cognito accepts an authenticator app's code", async () => {
    vi.mocked(authLib.getCurrentSession).mockResolvedValue(null);
    vi.mocked(authLib.answerTotp).mockResolvedValue(
      makeSession("mfa-token", "user@example.com"),
    );

    const { result } = renderHook(() => useAuth(), { wrapper: AuthProvider });
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    await act(async () => {
      await result.current.answerTotp({} as never, "123456");
    });

    expect(result.current.idToken).toBe("mfa-token");
  });

  it("holds no token or email once signing out has finished", async () => {
    vi.mocked(authLib.getCurrentSession).mockResolvedValue(
      makeSession("active-token", "user@example.com"),
    );
    vi.mocked(authLib.signOut).mockResolvedValue(undefined);

    const { result } = renderHook(() => useAuth(), { wrapper: AuthProvider });
    await waitFor(() => expect(result.current.idToken).toBe("active-token"));

    await act(async () => {
      await result.current.signOut();
    });

    expect(result.current).toMatchObject({ idToken: null, email: null });
  });
});

describe("reading the sign-in state", () => {
  it("throws when the component reading it is not inside AuthProvider", () => {
    expect(() => renderHook(() => useAuth())).toThrow(
      "useAuth must be used within AuthProvider",
    );
  });
});
