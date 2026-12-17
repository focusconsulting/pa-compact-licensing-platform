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

/** Forgets what the PA chose, once they have applied. */
export const clearSelection = () => sessionStorage.removeItem(SELECTION_KEY);
