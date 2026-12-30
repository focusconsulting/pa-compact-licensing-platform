import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { CognitoUserSession } from "amazon-cognito-identity-js";
import { vi } from "vitest";

import { useAuth } from "src/contexts/AuthContext";
import { getCurrentSession, type SignInEntry } from "src/lib/auth";

/** The session of a signed-in user, whose ID token is `"valid-token"`. */
export const SIGNED_IN_SESSION = {
  getIdToken: () => ({ getJwtToken: () => "valid-token" }),
} as CognitoUserSession;

/**
 * Makes `getCurrentSession` answer with a signed-in user's session, so that API calls are sent
 * with a token. The test file must itself call `vi.mock("src/lib/auth")`, because a mock applies
 * only to the file that declares it.
 */
export function answerCurrentSessionAsSignedIn() {
  vi.mocked(getCurrentSession).mockResolvedValue(SIGNED_IN_SESSION);
}

/**
 * Signs in the person with `email` for a page test. The test file must itself call
 * `vi.mock("src/lib/auth")` and `vi.mock("src/contexts/AuthContext")`.
 */
export function signInWithEmail(email: string) {
  vi.mocked(useAuth).mockReturnValue({
    isLoading: false,
    idToken: "valid-token",
    email,
    signOut: vi.fn(),
    signIn: vi.fn(),
    completeNewPassword: vi.fn(),
    verifyTotpSetup: vi.fn(),
    answerTotp: vi.fn(),
  });
  answerCurrentSessionAsSignedIn();
}

/** Signs the PA Jordan Sample in for a page test. The test file must mock what `signInWithEmail` names. */
export function signInAsPa() {
  signInWithEmail("jordan.sample@example.com");
}

/**
 * Stores which sign-in page the person last used, the PA one or the staff one, under the key
 * `src/lib/auth` reads it from.
 */
export function storeLastSignInEntry(entry: SignInEntry) {
  localStorage.setItem("pa-compact.signInEntry", entry);
}

/** Types `email` and `password` into the sign-in form on the page and presses Sign in. */
export async function typeEmailAndPasswordAndPressSignIn(
  email: string,
  password: string,
) {
  await userEvent.type(
    screen.getByRole("textbox", { name: /Email address/i }),
    email,
  );
  // A password field has no role to find it by, so it is found by its ID.
  await userEvent.type(document.getElementById("password")!, password);
  await userEvent.click(screen.getByRole("button", { name: /Sign in/i }));
}
