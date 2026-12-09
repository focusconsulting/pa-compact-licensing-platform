import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, render, screen, waitFor } from "@testing-library/react";

import type { CognitoUserSession } from "amazon-cognito-identity-js";

import { useAuth } from "src/contexts/AuthContext";
import { getCurrentSession } from "src/lib/auth";
import { CurrentUserProvider, useCurrentUser } from "./CurrentUserContext";

vi.mock("src/lib/auth");
vi.mock("src/contexts/AuthContext");

const KS_STATE_STAFF_USER = {
  user_id: "8f14e45f-ceea-467f-a0e6-2b5c3d1a9e2b",
  email: "pat@example.com",
  given_name: "Pat",
  family_name: "Morgan",
  role: "state_staff",
  state_code: "KS",
  is_active: true,
  permissions: ["read_general"],
};

/** Signs the user in with `idToken`, or out with `null`. */
function mockAuthWithIdToken(idToken: string | null) {
  vi.mocked(useAuth).mockReturnValue({
    isLoading: false,
    idToken,
    email: idToken && "pat@example.com",
    signOut: vi.fn(),
    signIn: vi.fn(),
    completeNewPassword: vi.fn(),
    verifyTotpSetup: vi.fn(),
    answerTotp: vi.fn(),
  });
}

function ShowUserEmailOrError() {
  const { user, error } = useCurrentUser();
  return <p>{user?.email ?? error ?? "nobody"}</p>;
}

function renderProvider() {
  return render(
    <CurrentUserProvider>
      <ShowUserEmailOrError />
    </CurrentUserProvider>,
  );
}

/** Holds the request to `/api/me` open until the test answers or fails it. */
function holdCurrentUserRequest() {
  let answer!: (response: Response) => void;
  let fail!: (reason: unknown) => void;
  vi.mocked(globalThis.fetch).mockImplementation(
    () =>
      new Promise<Response>((resolve, reject) => {
        answer = resolve;
        fail = reject;
      }),
  );
  const sent = () => waitFor(() => expect(globalThis.fetch).toHaveBeenCalled());
  return {
    answer: async (body: unknown) => {
      await sent();
      answer(Response.json(body));
    },
    fail: async (reason: unknown) => {
      await sent();
      fail(reason);
    },
  };
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(getCurrentSession).mockResolvedValue({
    getIdToken: () => ({ getJwtToken: () => "token" }),
  } as CognitoUserSession);
});

describe("CurrentUserProvider", () => {
  it("provides the signed-in user once /api/me answers", async () => {
    mockAuthWithIdToken("token");
    const request = holdCurrentUserRequest();

    renderProvider();
    await act(() => request.answer({ data: KS_STATE_STAFF_USER }));

    expect(await screen.findByText("pat@example.com")).toBeInTheDocument();
  });

  it("provides no user, and does not call the API, while signed out", () => {
    mockAuthWithIdToken(null);

    renderProvider();

    expect(screen.getByText("nobody")).toBeInTheDocument();
    expect(globalThis.fetch).not.toHaveBeenCalled();
  });

  it("provides no user when /api/me answers after the user has signed out", async () => {
    mockAuthWithIdToken("token");
    const request = holdCurrentUserRequest();
    const { rerender } = renderProvider();

    mockAuthWithIdToken(null);
    rerender(
      <CurrentUserProvider>
        <ShowUserEmailOrError />
      </CurrentUserProvider>,
    );
    await act(() => request.answer({ data: KS_STATE_STAFF_USER }));

    expect(screen.getByText("nobody")).toBeInTheDocument();
  });

  it("shows no error when /api/me fails after the provider is unmounted", async () => {
    mockAuthWithIdToken("token");
    const request = holdCurrentUserRequest();
    const { unmount } = renderProvider();

    unmount();
    await act(() => request.fail(new Error("offline")));

    expect(screen.queryByText("offline")).not.toBeInTheDocument();
  });
});
