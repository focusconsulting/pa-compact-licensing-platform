import type { components } from "src/api/schema";
import { api, responseDataOrThrow } from "src/lib/api";

export type Profile = components["schemas"]["ProfileOut"];
export type ProfileUpdate = components["schemas"]["ProfileUpdate"];
export type Residence = components["schemas"]["Residence"];

/** Loads the signed-in PA's profile. */
export const loadProfile = () =>
  responseDataOrThrow(api.GET("/api/me/profile"));

/** Saves the profile fields given; a field left out keeps its value. */
export const saveProfile = (profileUpdate: ProfileUpdate) =>
  responseDataOrThrow(api.PATCH("/api/me/profile", { body: profileUpdate }));

/** Shows the 10 digits the API stores as "(785) 555-0100". */
export function formatPhone(digits: string): string {
  return `(${digits.slice(0, 3)}) ${digits.slice(3, 6)}-${digits.slice(6)}`;
}
