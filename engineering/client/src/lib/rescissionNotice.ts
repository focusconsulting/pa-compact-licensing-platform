import { createOneTimeNotice } from "src/lib/oneTimeNotice";

/** A note that a state's staff just rescinded a PA's eligibility. It is kept until the PA's record shows it once. */
export interface RescissionNotice {
  practitionerId: string;
  /** The states where the PA held a privilege, which ended with their eligibility. */
  privilegeStateCodes: string[];
}

const rescissionNotice = createOneTimeNotice<RescissionNotice>(
  "pa-compact.rescission-notice",
);

/** Keeps a notice for the PA's record to show. */
export const leaveRescissionNotice = rescissionNotice.leave;

/** Returns the notice left for the PA's record, and forgets it, so it is shown once. Null when there is none. */
export const takeRescissionNotice = rescissionNotice.take;
