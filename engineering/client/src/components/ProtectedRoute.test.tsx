import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";

import { useAuth } from "src/contexts/AuthContext";
import { storeLastSignInEntry } from "src/tests/signIn";
import ProtectedRoute from "./ProtectedRoute";

const mockPush = vi.hoisted(() => vi.fn());

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: mockPush }) }));
vi.mock("src/contexts/AuthContext");

beforeEach(() => {
  vi.clearAllMocks();
});

describe("ProtectedRoute", () => {
  it("renders nothing while the session is loading", () => {
    vi.mocked(useAuth).mockReturnValue({
      isLoading: true,
      idToken: null,
      email: null,
    } as ReturnType<typeof useAuth>);

    const { container } = render(
      <ProtectedRoute>
        <div>Protected content</div>
      </ProtectedRoute>,
    );

    expect(container.firstChild).toBeNull();
    expect(screen.queryByText("Protected content")).not.toBeInTheDocument();
  });

  it("redirects to the staff sign-in page and renders nothing when not signed in, from a browser that has not signed in as a PA", async () => {
    vi.mocked(useAuth).mockReturnValue({
      isLoading: false,
      idToken: null,
      email: null,
    } as ReturnType<typeof useAuth>);

    const { container } = render(
      <ProtectedRoute>
        <div>Protected content</div>
      </ProtectedRoute>,
    );

    await waitFor(() => expect(mockPush).toHaveBeenCalledWith("/login"));
    expect(container.firstChild).toBeNull();
  });

  it("redirects a browser that last signed in as a PA to the PA sign-in page", async () => {
    storeLastSignInEntry("pa");
    vi.mocked(useAuth).mockReturnValue({
      isLoading: false,
      idToken: null,
      email: null,
    } as ReturnType<typeof useAuth>);

    render(
      <ProtectedRoute>
        <div>Protected content</div>
      </ProtectedRoute>,
    );

    await waitFor(() => expect(mockPush).toHaveBeenCalledWith("/pa/login"));
    localStorage.clear();
  });

  it("redirects to the sign-in page with signedOut=idle in the address when the visitor's last input was ten minutes ago", async () => {
    localStorage.setItem(
      "pa-compact.lastActivity",
      String(Date.now() - 10 * 60_000),
    );
    vi.mocked(useAuth).mockReturnValue({
      isLoading: false,
      idToken: null,
      email: null,
    } as ReturnType<typeof useAuth>);

    render(
      <ProtectedRoute>
        <div>Protected content</div>
      </ProtectedRoute>,
    );

    await waitFor(() =>
      expect(mockPush).toHaveBeenCalledWith("/login?signedOut=idle"),
    );
    localStorage.clear();
  });

  it("renders its children, with no redirect, when signed in", () => {
    vi.mocked(useAuth).mockReturnValue({
      isLoading: false,
      idToken: "valid-token",
      email: "user@example.com",
    } as ReturnType<typeof useAuth>);

    render(
      <ProtectedRoute>
        <div>Protected content</div>
      </ProtectedRoute>,
    );

    expect(screen.getByText("Protected content")).toBeInTheDocument();
    expect(mockPush).not.toHaveBeenCalled();
  });

  it("does not redirect while the session is loading", async () => {
    vi.mocked(useAuth).mockReturnValue({
      isLoading: true,
      idToken: null,
      email: null,
    } as ReturnType<typeof useAuth>);

    render(
      <ProtectedRoute>
        <div>content</div>
      </ProtectedRoute>,
    );

    // Long enough for a redirect to have happened, had the component asked for one.
    await new Promise((resolve) => {
      setTimeout(resolve, 50);
    });
    expect(mockPush).not.toHaveBeenCalled();
  });
});
