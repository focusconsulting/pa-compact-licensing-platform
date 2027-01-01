import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { useAuth } from "src/contexts/AuthContext";
import {
  useCurrentUser,
  type CurrentUser,
} from "src/contexts/CurrentUserContext";
import { expectNoAxeViolations } from "src/tests/axe";
import AppShell from "./AppShell";

vi.mock("src/contexts/AuthContext");
vi.mock("src/contexts/CurrentUserContext");
let pathname = "/";
const push = vi.fn();
vi.mock("next/navigation", () => ({
  usePathname: () => pathname,
  useRouter: () => ({ push }),
}));

const signOut = vi.fn();

const KS_STATE_STAFF: CurrentUser = {
  user_id: "8f14e45f-ceea-467f-a0e6-2b5c3d1a9e2b",
  email: "taylor@example.com",
  given_name: "Taylor",
  family_name: "Sample",
  role: "state_staff",
  state_code: "KS",
  is_active: true,
  permissions: ["read_general", "write"],
};

/** Signs in as Kansas state staff changed by `user`, or signs out with `null`. */
function setCurrentUser(user: Partial<CurrentUser> | null) {
  vi.mocked(useCurrentUser).mockReturnValue({
    user: user && { ...KS_STATE_STAFF, ...user },
    error: null,
  });
}

/** Renders the frame around a page whose only content is the heading "Page". */
function renderAppShell() {
  return render(
    <AppShell>
      <h1>Page</h1>
    </AppShell>,
  );
}

/** The text of each link in the primary navigation, in order. */
const getPrimaryNavLinkTexts = () =>
  within(screen.getByRole("navigation", { name: "Primary navigation" }))
    .getAllByRole("link")
    .map((link) => link.textContent);

beforeEach(() => {
  vi.clearAllMocks();
  pathname = "/";
  vi.mocked(useAuth).mockReturnValue({
    isLoading: false,
    idToken: "token",
    email: "taylor@example.com",
    signOut,
    signIn: vi.fn(),
    completeNewPassword: vi.fn(),
    verifyTotpSetup: vi.fn(),
    answerTotp: vi.fn(),
  });
});

describe("the header, navigation, and footer around every page", () => {
  it("shows the site name linked to the home page, with no navigation or Sign out, while signed out", () => {
    setCurrentUser(null);

    renderAppShell();

    expect(screen.getByRole("link", { name: "PA Compact" })).toHaveAttribute(
      "href",
      "/",
    );
    expect(
      screen.queryByRole("navigation", { name: "Primary navigation" }),
    ).toBeNull();
    expect(screen.queryByRole("button", { name: "Sign out" })).toBeNull();
  });

  it("puts the page in main, after a skip link to it", () => {
    setCurrentUser(null);

    renderAppShell();

    expect(
      screen.getByRole("link", { name: "Skip to main content" }),
    ).toHaveAttribute("href", "#main-content");
    expect(screen.getByRole("main")).toHaveAttribute("id", "main-content");
    expect(
      within(screen.getByRole("main")).getByRole("heading"),
    ).toHaveTextContent("Page");
  });

  it("shows a PA the Dashboard, Application, and Your profile links, then their name", () => {
    setCurrentUser({
      role: "licensee",
      state_code: null,
      permissions: ["manage_own_record"],
    });

    renderAppShell();

    expect(getPrimaryNavLinkTexts()).toEqual([
      "Dashboard",
      "Application",
      "Your profile",
      "Taylor Sample",
    ]);
  });

  it("links a PA's name to their profile", () => {
    setCurrentUser({
      role: "licensee",
      state_code: null,
      permissions: ["manage_own_record"],
    });

    renderAppShell();

    expect(screen.getByRole("link", { name: "Taylor Sample" })).toHaveAttribute(
      "href",
      "/profile",
    );
  });

  it("shows a PA with no name their email, linked to their profile", () => {
    setCurrentUser({
      given_name: null,
      family_name: null,
      role: "licensee",
      state_code: null,
      permissions: ["manage_own_record"],
    });

    renderAppShell();

    expect(
      screen.getByRole("link", { name: "taylor@example.com" }),
    ).toHaveAttribute("href", "/profile");
  });

  it("shows state staff the links for a state's work, and Your profile", () => {
    setCurrentUser({});

    renderAppShell();

    expect(getPrimaryNavLinkTexts()).toEqual([
      "Home",
      "Applications to review",
      "Upload license records",
      "Past uploads",
      "PA records",
      "State contacts",
      "Your profile",
    ]);
  });

  it("shows state staff their name with their state's code", () => {
    setCurrentUser({});

    renderAppShell();

    expect(screen.getByText("Taylor Sample, KS")).toBeInTheDocument();
  });

  it("shows Commission staff the Home, PA records, Settings, State contacts, and Your profile links", () => {
    setCurrentUser({
      role: "compact_admin",
      state_code: null,
      permissions: ["read_general", "read_private", "compact_admin"],
    });

    renderAppShell();

    expect(getPrimaryNavLinkTexts()).toEqual([
      "Home",
      "PA records",
      "Settings",
      "State contacts",
      "Your profile",
    ]);
  });

  it("shows Commission staff their name with no state", () => {
    setCurrentUser({
      role: "compact_admin",
      state_code: null,
      permissions: ["read_general", "read_private", "compact_admin"],
    });

    renderAppShell();

    expect(screen.getByText("Taylor Sample")).toBeInTheDocument();
  });

  it("marks the Applications to review link as current on a page under /applications", () => {
    pathname = "/applications/42";
    setCurrentUser({});

    renderAppShell();

    expect(
      screen.getByRole("link", { name: "Applications to review" }),
    ).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("link", { name: "Home" })).not.toHaveAttribute(
      "aria-current",
    );
  });

  it("signs out without navigating when Sign out is clicked on the home page", async () => {
    setCurrentUser({});

    renderAppShell();
    await userEvent.click(screen.getByRole("button", { name: "Sign out" }));

    expect(signOut).toHaveBeenCalled();
    expect(push).not.toHaveBeenCalled();
  });

  // Signing out on a signed-in page would redirect to the sign-in page, so the user is taken home first.
  it("navigates to the home page, then signs out there, when Sign out is clicked on another page", async () => {
    pathname = "/dashboard";
    setCurrentUser({});

    const { rerender } = renderAppShell();
    await userEvent.click(screen.getByRole("button", { name: "Sign out" }));

    expect(push).toHaveBeenCalledWith("/");
    expect(signOut).not.toHaveBeenCalled();

    pathname = "/";
    rerender(
      <AppShell>
        <h1>Page</h1>
      </AppShell>,
    );

    expect(signOut).toHaveBeenCalled();
  });

  it("opens the navigation from the Menu button, and closes it from its close button", async () => {
    setCurrentUser({});

    renderAppShell();
    const nav = screen.getByRole("navigation", { name: "Primary navigation" });
    await userEvent.click(screen.getByRole("button", { name: "Menu" }));
    expect(nav).toHaveClass("is-visible");
    await userEvent.click(within(nav).getByRole("button", { name: /close/i }));

    expect(nav).not.toHaveClass("is-visible");
  });

  it("links the footer to the Commission's pages", () => {
    setCurrentUser(null);

    renderAppShell();

    expect(screen.getByRole("link", { name: "Return to top" })).toHaveAttribute(
      "href",
      "#top",
    );
    const links = within(
      screen.getByRole("navigation", { name: "Important links" }),
    ).getAllByRole("link");
    expect(links.map((link) => link.textContent)).toEqual([
      "About PA Compact Commission",
      "Accessibility support",
      "Privacy policy",
    ]);
    expect(
      screen.getByText("An official website of the PA Compact Commission"),
    ).toBeInTheDocument();
  });

  it.each([
    ["signed out", null],
    ["signed in", {}],
  ])("has no accessibility errors while %s", async (_signedInOrOut, user) => {
    setCurrentUser(user);

    const { container } = renderAppShell();

    await expectNoAxeViolations(container);
  });
});
