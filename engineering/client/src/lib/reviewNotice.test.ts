import { beforeEach, describe, expect, it } from "vitest";

import {
  type ReviewNotice,
  storeReviewNoticeForApplicationList,
  readAndClearReviewNotice,
} from "./reviewNotice";

const REQUEST_SENT_NOTICE: ReviewNotice = {
  kind: "requested",
  name: "Jordan Sample",
  answerBy: "2026-12-13",
};

beforeEach(() => {
  window.sessionStorage.clear();
});

describe("the notice left for the list of applications", () => {
  it("is returned the first time it is read", () => {
    storeReviewNoticeForApplicationList(REQUEST_SENT_NOTICE);

    expect(readAndClearReviewNotice()).toEqual(REQUEST_SENT_NOTICE);
  });

  it("is null the second time it is read", () => {
    storeReviewNoticeForApplicationList(REQUEST_SENT_NOTICE);
    readAndClearReviewNotice();

    expect(readAndClearReviewNotice()).toBeNull();
  });

  it("is null when none was left", () => {
    expect(readAndClearReviewNotice()).toBeNull();
  });
});
