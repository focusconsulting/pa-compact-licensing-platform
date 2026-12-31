import { afterEach, describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";

import { useAuth } from "src/contexts/AuthContext";
import { IDLE_LIMIT_MS, recordActivity } from "src/lib/activity";
import { storeLastSignInEntry } from "src/tests/signIn";
import ProtectedRoute from "./ProtectedRoute";

const mockPush = vi.hoisted(() => vi.fn());

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: mockPush }) }));
vi.mock("src/contexts/AuthContext");

type AuthState = Pick<
  ReturnType<typeof useAuth>,
  "isLoading" | "idToken" | "email"
>;

const SESSION_STILL_LOADING: AuthState = {
  isLoading: true,
  idToken: null,
  email: null,
};
const NOT_SIGNED_IN: AuthState = {
  isLoading: false,
  idToken: null,
  email: null,
};
const SIGNED_IN: AuthState = {
  isLoading: false,
  idToken: "valid-token",
  email: "user@example.com",
};

beforeEach(() => {
  vi.clearAllMocks();
});

afterEach(() => {
  localStorage.clear();
});

/** Renders the text "Protected content" inside a protected route, for a visitor in `authState`. */
function renderProtectedContent(authState: AuthState) {
  vi.mocked(useAuth).mockReturnValue(authState as ReturnType<typeof useAuth>);
  return render(
    <ProtectedRoute>
      <div>Protected content</div>
    </ProtectedRoute>,
  );
}

describe("a page only a signed-in person may see", () => {
  it("renders nothing while the session is loading", () => {
    const { container } = renderProtectedContent(SESSION_STILL_LOADING);

    expect(container).toBeEmptyDOMElement();
  });

  it("does not redirect while the session is loading", async () => {
    renderProtectedContent(SESSION_STILL_LOADING);

    // Long enough for a redirect to have happened, had the component asked for one.
    await new Promise((resolve) => {
      setTimeout(resolve, 50);
    });
    expect(mockPush).not.toHaveBeenCalled();
  });

  it("redirects to the staff sign-in page and renders nothing when not signed in, from a browser that has not signed in as a PA", async () => {
    const { container } = renderProtectedContent(NOT_SIGNED_IN);

    await waitFor(() => expect(mockPush.mock.calls).toEqual([["/login"]]));
    expect(container).toBeEmptyDOMElement();
  });

  it("redirects to the PA sign-in page when not signed in, from a browser that last signed in as a PA", async () => {
    storeLastSignInEntry("pa");

    renderProtectedContent(NOT_SIGNED_IN);

    await waitFor(() => expect(mockPush.mock.calls).toEqual([["/pa/login"]]));
  });

  it("redirects to the staff sign-in page with signedOut=idle when the last input was ten minutes ago", async () => {
    recordActivity(Date.now() - IDLE_LIMIT_MS);

    renderProtectedContent(NOT_SIGNED_IN);

    await waitFor(() =>
      expect(mockPush.mock.calls).toEqual([["/login?signedOut=idle"]]),
    );
  });

  it("renders its children, with no redirect, when signed in", () => {
    renderProtectedContent(SIGNED_IN);

    expect(screen.getByText("Protected content")).toBeInTheDocument();
    expect(mockPush).not.toHaveBeenCalled();
  });
});
