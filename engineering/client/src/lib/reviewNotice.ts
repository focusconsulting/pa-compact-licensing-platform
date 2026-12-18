import { createOneTimeNotice } from "src/lib/oneTimeNotice";

/**
 * What a state's staff just did to an application, kept until the list of applications shows
 * it once.
 */
export type ReviewNotice =
  | {
      /** The PA was asked for more information. */
      kind: "requested";
      /** The PA's name. */
      name: string;
      /** The last day the state must have the PA's answer (`YYYY-MM-DD`). */
      answerBy: string;
    }
  | {
      /** The state withdrew the application because the PA did not answer in time. */
      kind: "withdrawn";
      name: string;
      practitionerId: string;
      /** The last day the PA had to answer (`YYYY-MM-DD`). */
      answerBy: string;
    }
  | {
      /** The state recorded its decision. */
      kind: "eligible" | "notEligible";
      name: string;
      /** The PA's ID, for the link to their record. */
      practitionerId: string;
      /** The name of the state that decided, which a PA found not eligible appeals to. */
      stateName: string;
    };

const reviewNotice = createOneTimeNotice<ReviewNotice>(
  "pa-compact.review-notice",
);

/** Keeps a notice for the list of applications to show. */
export const leaveReviewNotice = reviewNotice.leave;

/** Returns the notice left for the list, and forgets it, so it is shown once. Null when there is none. */
export const takeReviewNotice = reviewNotice.take;
