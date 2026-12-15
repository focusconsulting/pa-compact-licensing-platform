import {
  type ApplicationCase,
  loadApplicationCase,
} from "src/lib/applicationReview";
import {
  type RecordOutcome,
  useRecordFromAddress,
} from "src/lib/useRecordFromAddress";

/** What a page about one application shows: the application, or why there is none to show. */
export type CaseOutcome = RecordOutcome<ApplicationCase>;

/** Loads the application named in the address for the signed-in user's state, and again whenever `version` changes. Returns null until the load ends. */
export const useApplicationCase = (version = 0): CaseOutcome | null =>
  useRecordFromAddress(loadApplicationCase, version);
