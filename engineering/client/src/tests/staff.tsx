import { render } from "@testing-library/react";
import type { CognitoUserSession } from "amazon-cognito-identity-js";
import type { ReactElement } from "react";
import { vi } from "vitest";

import { useAuth } from "src/contexts/AuthContext";
import {
  type CurrentUser,
  CurrentUserProvider,
} from "src/contexts/CurrentUserContext";
import { getCurrentSession } from "src/lib/auth";
import { successResponse } from "src/tests/application";

/**
 * Signs a staff member in for a page test. The test file must itself call
 * `vi.mock("src/lib/auth")` and `vi.mock("src/contexts/AuthContext")`, because a mock applies
 * only to the file that declares it.
 */
export function signInAsStaff() {
  vi.mocked(useAuth).mockReturnValue({
    isLoading: false,
    idToken: "valid-token",
    email: "staff@example.org",
    signOut: vi.fn(),
    signIn: vi.fn(),
    completeNewPassword: vi.fn(),
    verifyTotpSetup: vi.fn(),
    answerTotp: vi.fn(),
  });
  vi.mocked(getCurrentSession).mockResolvedValue({
    getIdToken: () => ({ getJwtToken: () => "valid-token" }),
  } as CognitoUserSession);
}

/** Taylor Sample, who works for `stateCode` and holds `permissions` there; Commission staff when `stateCode` is null. */
export function staffUser(
  stateCode: string | null,
  permissions: CurrentUser["permissions"] = ["read_general"],
): CurrentUser {
  return {
    user_id: "8f14e45f-ceea-467f-a0e6-2b5c3d1a9e2b",
    email: "staff@example.org",
    given_name: "Taylor",
    family_name: "Sample",
    role: stateCode ? "state_staff" : "compact_admin",
    state_code: stateCode,
    is_active: true,
    permissions: stateCode ? permissions : ["read_general", "compact_admin"],
  };
}

/** The answer to `GET /api/me` for that staff member. */
export const meResponse = (
  stateCode: string | null,
  permissions?: CurrentUser["permissions"],
) => successResponse(staffUser(stateCode, permissions));

/** Renders a page as the signed-in user sees it. */
export function renderSignedIn(page: ReactElement) {
  return render(<CurrentUserProvider>{page}</CurrentUserProvider>);
}
