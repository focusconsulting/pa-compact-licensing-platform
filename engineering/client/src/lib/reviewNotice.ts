/**
 * What a state's staff just did to an application, kept until the list of applications shows
 * it once. It is kept in the browser tab's session storage, so it survives the move to the list
 * and is gone when the tab closes.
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

/** The key under which the browser tab's session storage holds the notice. */
const REVIEW_NOTICE_STORAGE_KEY = "pa-compact.review-notice";

/** Stores `notice` in the browser tab for the list of applications to show. */
export function storeReviewNoticeForApplicationList(notice: ReviewNotice) {
  window.sessionStorage.setItem(
    REVIEW_NOTICE_STORAGE_KEY,
    JSON.stringify(notice),
  );
}

/** Returns the notice stored for the list of applications, and removes it, so it is shown once. Returns null when there is none. */
export function readAndClearReviewNotice(): ReviewNotice | null {
  const storedNotice = window.sessionStorage.getItem(REVIEW_NOTICE_STORAGE_KEY);
  if (storedNotice === null) return null;
  window.sessionStorage.removeItem(REVIEW_NOTICE_STORAGE_KEY);
  return JSON.parse(storedNotice) as ReviewNotice;
}
