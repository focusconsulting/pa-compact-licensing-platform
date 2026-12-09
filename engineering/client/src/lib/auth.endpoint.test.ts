import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";

const MockCognitoUserPool = vi.hoisted(() =>
  vi.fn(
    class {
      getCurrentUser = vi.fn(() => null);
    },
  ),
);

vi.mock("amazon-cognito-identity-js", () => ({
  CognitoUserPool: MockCognitoUserPool,
  CognitoUser: vi.fn(),
  AuthenticationDetails: vi.fn(),
}));

describe("user pool endpoint", () => {
  beforeEach(() => {
    vi.resetModules();
    MockCognitoUserPool.mockClear();
    vi.stubEnv("NEXT_PUBLIC_COGNITO_USER_POOL_ID", "local_licensing");
    vi.stubEnv("NEXT_PUBLIC_COGNITO_CLIENT_ID", "licensing-local-client");
  });

  afterEach(() => {
    vi.unstubAllEnvs();
  });

  it("creates the user pool with NEXT_PUBLIC_COGNITO_ENDPOINT_URL when it is set", async () => {
    vi.stubEnv("NEXT_PUBLIC_COGNITO_ENDPOINT_URL", "http://localhost:9229");
    const { signOut } = await import("./auth");

    signOut();

    expect(MockCognitoUserPool).toHaveBeenCalledWith({
      UserPoolId: "local_licensing",
      ClientId: "licensing-local-client",
      endpoint: "http://localhost:9229",
    });
  });

  it("creates the user pool with no endpoint, so the SDK calls Cognito itself, when the variable is empty", async () => {
    vi.stubEnv("NEXT_PUBLIC_COGNITO_ENDPOINT_URL", "");
    const { signOut } = await import("./auth");

    signOut();

    expect(MockCognitoUserPool).toHaveBeenCalledWith(
      expect.objectContaining({ endpoint: undefined }),
    );
  });
});
