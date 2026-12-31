import { afterEach, describe, it, expect, vi, beforeEach } from "vitest";
import type { CognitoUserSession } from "amazon-cognito-identity-js";

import { recordActivity } from "src/lib/activity";
import * as authLib from "src/lib/auth";
import { answerFetch } from "src/tests/fetch";
import { api, authFetch, publicApi } from "./api";

vi.mock("src/lib/auth");

/** Makes the stored session one whose ID token is `token`. */
function signInWithIdToken(token: string) {
  vi.mocked(authLib.getCurrentSession).mockResolvedValue({
    getIdToken: () => ({ getJwtToken: () => token }),
  } as CognitoUserSession);
}

beforeEach(() => {
  vi.clearAllMocks();
});

afterEach(() => {
  localStorage.clear();
});

describe("the API client for signed-in requests", () => {
  it("returns the API's body for /api/me", async () => {
    signInWithIdToken("my-token");
    answerFetch({ data: { email: "pat.morgan@example.com" } });

    const { data } = await api.GET("/api/me");

    expect(data).toEqual({ data: { email: "pat.morgan@example.com" } });
  });

  it("sends the session's ID token to the API's base URL", async () => {
    signInWithIdToken("my-token");
    const fetchSpy = answerFetch({});

    await api.GET("/api/me");

    const [request] = fetchSpy.mock.calls[0] as [Request];
    expect(request.url).toBe("http://api.test/api/me");
    expect(request.headers.get("Authorization")).toBe("Bearer my-token");
  });

  it('rejects with "Not authenticated" when no one is signed in', async () => {
    vi.mocked(authLib.getCurrentSession).mockResolvedValue(null);

    await expect(api.GET("/api/me")).rejects.toThrow("Not authenticated");
  });

  it("does not renew the session of a person who has been idle for ten minutes, and sends nothing", async () => {
    signInWithIdToken("my-token");
    recordActivity(Date.now() - 10 * 60_000);
    const fetchSpy = answerFetch({});

    await expect(api.GET("/api/me")).rejects.toThrow("Not authenticated");

    expect(authLib.getCurrentSession).not.toHaveBeenCalled();
    expect(fetchSpy).not.toHaveBeenCalled();
    localStorage.clear();
  });
});

describe("the API client for requests that need no sign-in", () => {
  it("calls the API with no Authorization header when nobody is signed in", async () => {
    vi.mocked(authLib.getCurrentSession).mockResolvedValue(null);
    const fetchSpy = answerFetch({ data: [] });

    await publicApi.GET("/api/public/states");

    const [request] = fetchSpy.mock.calls[0] as [Request];
    expect(request.url).toBe("http://api.test/api/public/states");
    expect(request.headers.has("Authorization")).toBe(false);
  });
});

describe("fetching from the API with the session's token", () => {
  it('rejects with "Not authenticated" when no one is signed in', async () => {
    vi.mocked(authLib.getCurrentSession).mockResolvedValue(null);

    await expect(authFetch("/api/test")).rejects.toThrow("Not authenticated");
  });

  it("sends the token with the caller's headers, method, and body", async () => {
    signInWithIdToken("token-abc");
    const fetchSpy = answerFetch({});

    await authFetch("/api/data", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: '{"key":"val"}',
    });

    expect(fetchSpy.mock.calls).toEqual([
      [
        "http://api.test/api/data",
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Authorization: "Bearer token-abc",
          },
          body: '{"key":"val"}',
        },
      ],
    ]);
  });
});

describe("the API client in a build without NEXT_PUBLIC_API_BASE_URL", () => {
  it("requests the path with no host, so the browser uses the page's own origin", async () => {
    vi.stubEnv("NEXT_PUBLIC_API_BASE_URL", undefined);
    vi.resetModules();
    const fetchSpy = answerFetch({});
    const { authFetch: authFetchWithoutBaseUrl } = await import("./api");
    signInWithIdToken("token");

    await authFetchWithoutBaseUrl("/api/test");

    expect(fetchSpy).toHaveBeenCalledWith("/api/test", expect.anything());
    vi.unstubAllEnvs();
  });
});
