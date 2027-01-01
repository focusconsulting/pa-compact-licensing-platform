import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, render, screen, waitFor } from "@testing-library/react";

import { useAuth } from "src/contexts/AuthContext";
import { getCurrentSession } from "src/lib/auth";
import { answerCurrentSessionAsSignedIn } from "src/tests/signIn";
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

/** Shows what the provider gives: the user's email, or the error as JSON, or "nobody" when it gives neither. */
function ShowUserEmailOrError() {
  const { user, error } = useCurrentUser();
  return <p>{user?.email ?? (error ? JSON.stringify(error) : "nobody")}</p>;
}

/** Renders the provider around a component that shows the user or error the provider gives. */
function renderCurrentUserProvider() {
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
  const waitUntilRequestIsSent = () =>
    waitFor(() => expect(globalThis.fetch).toHaveBeenCalled());
  return {
    answer: async (body: unknown) => {
      await waitUntilRequestIsSent();
      answer(Response.json(body));
    },
    fail: async (reason: unknown) => {
      await waitUntilRequestIsSent();
      fail(reason);
    },
  };
}

beforeEach(() => {
  vi.clearAllMocks();
  answerCurrentSessionAsSignedIn();
});

describe("the signed-in user shared with every page", () => {
  it("provides the signed-in user once /api/me answers", async () => {
    mockAuthWithIdToken("token");
    const request = holdCurrentUserRequest();

    renderCurrentUserProvider();
    await act(() => request.answer({ data: KS_STATE_STAFF_USER }));

    expect(await screen.findByText("pat@example.com")).toBeInTheDocument();
  });

  it("provides no user, and does not call the API, while signed out", () => {
    mockAuthWithIdToken(null);

    renderCurrentUserProvider();

    expect(screen.getByText("nobody")).toBeInTheDocument();
    expect(globalThis.fetch).not.toHaveBeenCalled();
  });

  it("provides no user when /api/me answers after the user has signed out", async () => {
    mockAuthWithIdToken("token");
    const request = holdCurrentUserRequest();
    const { rerender } = renderCurrentUserProvider();

    mockAuthWithIdToken(null);
    rerender(
      <CurrentUserProvider>
        <ShowUserEmailOrError />
      </CurrentUserProvider>,
    );
    await act(() => request.answer({ data: KS_STATE_STAFF_USER }));

    expect(screen.getByText("nobody")).toBeInTheDocument();
  });

  it('provides the error key "notAuthenticated" when the signed-in user has no session', async () => {
    mockAuthWithIdToken("token");
    vi.mocked(getCurrentSession).mockResolvedValue(null);

    renderCurrentUserProvider();

    expect(
      await screen.findByText('{"key":"notAuthenticated"}'),
    ).toBeInTheDocument();
  });

  it("provides the HTTP status as the error detail when /api/me answers 403", async () => {
    mockAuthWithIdToken("token");
    vi.mocked(globalThis.fetch).mockResolvedValue(
      Response.json({ code: "FORBIDDEN", details: [] }, { status: 403 }),
    );

    renderCurrentUserProvider();

    expect(await screen.findByText('{"detail":"403"}')).toBeInTheDocument();
  });

  it('provides the error key "load" when the request fails with a value that is not an Error', async () => {
    mockAuthWithIdToken("token");
    vi.mocked(getCurrentSession).mockRejectedValue("offline");

    renderCurrentUserProvider();

    expect(await screen.findByText('{"key":"load"}')).toBeInTheDocument();
  });

  it("provides no error when /api/me fails after the user has signed out", async () => {
    mockAuthWithIdToken("token");
    const request = holdCurrentUserRequest();
    const { rerender } = renderCurrentUserProvider();

    mockAuthWithIdToken(null);
    rerender(
      <CurrentUserProvider>
        <ShowUserEmailOrError />
      </CurrentUserProvider>,
    );
    await act(() => request.fail(new Error("offline")));

    expect(screen.getByText("nobody")).toBeInTheDocument();
  });
});
