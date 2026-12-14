import type { components } from "src/api/schema";
import type { CurrentUser } from "src/contexts/CurrentUserContext";
import { api, responseDataOrThrow } from "src/lib/api";
import { ApiError } from "src/lib/apiError";
import { portalFor } from "src/lib/navigation";

export type MemberContact = components["schemas"]["MemberContactOut"];

/** What the contacts page shows: the directory, or why the user cannot see it. */
export type MemberContactsOutcome =
  | { kind: "loaded"; members: MemberContact[] }
  | { kind: "notMember" }
  | { kind: "notStaff" }
  | { kind: "failed" };

/**
 * Every member state's contact, read from the route the user may use: the Commission's for
 * Commission staff, and their own state's for state staff. Anyone else, such as a PA, is not shown
 * it. The API answers 404 to staff whose state is not a member of the compact.
 */
export async function loadMemberContacts(
  user: CurrentUser,
): Promise<MemberContactsOutcome> {
  const portal = portalFor(user.permissions);
  const stateCode = user.state_code;
  if (portal !== "commission" && !(portal === "state" && stateCode)) {
    return { kind: "notStaff" };
  }
  try {
    const members = await responseDataOrThrow(
      portal === "commission"
        ? api.GET("/api/commission/member-contacts")
        : api.GET("/api/states/{state_code}/member-contacts", {
            params: { path: { state_code: stateCode as string } },
          }),
    );
    return { kind: "loaded", members };
  } catch (error) {
    if (error instanceof ApiError && error.code === "NOT_FOUND") {
      return { kind: "notMember" };
    }
    return { kind: "failed" };
  }
}
