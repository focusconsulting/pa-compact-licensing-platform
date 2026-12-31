import { render } from "@testing-library/react";
import type { ReactElement } from "react";

import {
  type CurrentUser,
  CurrentUserProvider,
} from "src/contexts/CurrentUserContext";
import { successResponse } from "src/tests/application";
import { signInWithEmail } from "src/tests/signIn";

/**
 * Signs a staff member in for a page test. The test file must itself call
 * `vi.mock("src/lib/auth")` and `vi.mock("src/contexts/AuthContext")`, because a mock applies
 * only to the file that declares it.
 */
export function signInAsStaff() {
  signInWithEmail("staff@example.org");
}

/**
 * Makes the staff member Taylor Sample. With a `stateCode`, Taylor works for that state and holds
 * `permissions` there. With a null `stateCode`, Taylor is a Commission administrator, and
 * `permissions` is ignored.
 */
export function makeStaffUser(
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

/** Makes the API's answer to `GET /api/me` for the staff member `makeStaffUser` makes from the same arguments. */
export const currentUserResponseForStaff = (
  stateCode: string | null,
  permissions?: CurrentUser["permissions"],
) => successResponse(makeStaffUser(stateCode, permissions));

/** Renders `page` as the signed-in user sees it: inside the provider that loads the current user. */
export function renderSignedIn(page: ReactElement) {
  return render(<CurrentUserProvider>{page}</CurrentUserProvider>);
}
