import type { components } from "src/api/schema";
import type { UploadedDocument } from "src/components/FilePickerField";
import { api, responseDataOrThrow } from "src/lib/api";

export type PrivilegeOptions = components["schemas"]["PrivilegeOptionsOut"];
export type StateChoice = components["schemas"]["StateChoiceOut"];

/** Loads the states the signed-in PA can apply to, and why other member states are left off. */
export const loadPrivilegeOptions = () =>
  responseDataOrThrow(api.GET("/api/me/privilege-requests/options"));

/** Cents as dollars, such as `"$1,100.00"`. */
export const formatCents = (cents: number) =>
  new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" }).format(
    cents / 100,
  );

/** State names joined as a sentence would, such as "Ohio, Iowa, and Utah". */
export const listStateNames = (names: string[]) =>
  new Intl.ListFormat("en-US", { type: "conjunction" }).format(names);

/** What the PA chose on the Choose states page: the states, and the proof uploaded for each state that asks for one. */
export interface PrivilegeSelection {
  stateCodes: string[];
  proofs: Record<string, UploadedDocument>;
}

// Kept in the browser tab until the PA applies, because the API stores nothing before then.
const SELECTION_KEY = "privilegeSelection";

/** Saves what the PA chose in the browser tab. */
export const saveSelection = (selection: PrivilegeSelection) =>
  sessionStorage.setItem(SELECTION_KEY, JSON.stringify(selection));

/** What the PA chose, or null when they have not chosen yet in this tab. */
export function readSelection(): PrivilegeSelection | null {
  const saved = sessionStorage.getItem(SELECTION_KEY);
  return saved ? (JSON.parse(saved) as PrivilegeSelection) : null;
}
