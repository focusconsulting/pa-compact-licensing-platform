import type { components } from "src/api/schema";
import { api, unwrap } from "src/lib/api";

export type MemberContact = components["schemas"]["MemberContactOut"];

/**
 * Every member state's contact. The Commission reads it under `/commission`; a state's
 * staff under their own state, since neither can use the other's routes.
 */
export const loadMemberContacts = (stateCode: string | null | undefined) =>
  stateCode
    ? unwrap(
        api.GET("/api/states/{state_code}/member-contacts", {
          params: { path: { state_code: stateCode } },
        }),
      )
    : unwrap(api.GET("/api/commission/member-contacts"));
