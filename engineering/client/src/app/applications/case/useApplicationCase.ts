import {
  type ApplicationCase,
  loadApplicationCase,
} from "src/lib/applicationReview";
import {
  type ItemFromAddressOutcome,
  useItemFromAddress,
} from "src/lib/useItemFromAddress";

/** What a page about one application shows: the application, or why there is none to show. */
export type CaseOutcome = ItemFromAddressOutcome<ApplicationCase>;

/** Loads the application named in the address for the signed-in user's state, and again whenever `reloadCount` changes. Returns null until the load ends. */
export const useApplicationCase = (reloadCount = 0): CaseOutcome | null =>
  useItemFromAddress(loadApplicationCase, reloadCount);
