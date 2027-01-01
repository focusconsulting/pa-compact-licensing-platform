import type { components } from "src/api/schema";
import type { UploadedDocument } from "src/components/FilePickerField";
import { api, responseDataOrThrow } from "src/lib/api";

export type PrivilegeOptions = components["schemas"]["PrivilegeOptionsOut"];
export type StateChoice = components["schemas"]["StateChoiceOut"];
export type RequestToPay = components["schemas"]["RequestToPayOut"];
export type AwaitingPayment = components["schemas"]["AwaitingPaymentOut"];
export type Payment = components["schemas"]["TransactionOut"];
export type PrivilegeApplication =
  components["schemas"]["PrivilegeApplicationCreate"];

/** The privilege attestation only a state whose jurisprudence requirement is an attestation asks for. */
export const JURISPRUDENCE_ATTESTATION_CODE = "jurisprudence";

/** Loads the states the signed-in PA can apply to, and why other member states are left off. */
export const loadPrivilegeOptions = () =>
  responseDataOrThrow(api.GET("/api/me/privilege-requests/options"));

/** Loads the current privilege attestations, in the order to show them. */
export const loadPrivilegeAttestations = () =>
  responseDataOrThrow(
    api.GET("/api/public/attestations", {
      params: { query: { applies_to: "privilege" } },
    }),
  );

/** Creates a request awaiting payment in each chosen state. */
export const applyForPrivileges = (application: PrivilegeApplication) =>
  responseDataOrThrow(
    api.POST("/api/me/privilege-requests", { body: application }),
  );

/** Loads the PA's requests awaiting payment, with the fees a checkout would charge today. */
export const loadAwaitingPayment = () =>
  responseDataOrThrow(api.GET("/api/me/privilege-requests/awaiting-payment"));

/** Starts a checkout for these requests and returns the payment provider's page to send the PA to. */
export const startCheckout = (privilegeRequestIds: string[]) =>
  responseDataOrThrow(
    api.POST("/api/me/payments/checkout", {
      body: { privilege_request_ids: privilegeRequestIds },
    }),
  );

/** Loads the PA's paid checkouts, newest first. */
export const loadPayments = () =>
  responseDataOrThrow(api.GET("/api/me/transactions"));

/** Returns `cents` as dollars, such as `"$1,100.00"`. */
export const formatCents = (cents: number) =>
  new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" }).format(
    cents / 100,
  );

/** Returns the state names joined as a sentence would join them, such as "Ohio, Iowa, and Utah". */
export const listStateNames = (names: string[]) =>
  new Intl.ListFormat("en-US", { type: "conjunction" }).format(names);

/** What the PA chose on the Choose states page: the states, and the proof uploaded for each state that asks for one. */
export interface PrivilegeSelection {
  stateCodes: string[];
  proofs: Record<string, UploadedDocument>;
}

// The key under which the browser tab's session storage holds what the PA chose. It is kept there
// until the PA applies, because the API stores nothing before then.
const PRIVILEGE_SELECTION_STORAGE_KEY = "privilegeSelection";

/** Stores what the PA chose in the browser tab. */
export const storePrivilegeSelection = (selection: PrivilegeSelection) =>
  sessionStorage.setItem(
    PRIVILEGE_SELECTION_STORAGE_KEY,
    JSON.stringify(selection),
  );

/** Returns what the PA chose, or null when they have not chosen yet in this tab. */
export function readPrivilegeSelection(): PrivilegeSelection | null {
  const storedSelection = sessionStorage.getItem(
    PRIVILEGE_SELECTION_STORAGE_KEY,
  );
  return storedSelection
    ? (JSON.parse(storedSelection) as PrivilegeSelection)
    : null;
}

/** Removes what the PA chose from the browser tab, once they have applied. */
export const clearPrivilegeSelection = () =>
  sessionStorage.removeItem(PRIVILEGE_SELECTION_STORAGE_KEY);
