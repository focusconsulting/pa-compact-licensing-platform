import { beforeEach, describe, expect, it } from "vitest";

import {
  type ReviewNotice,
  leaveReviewNotice,
  takeReviewNotice,
} from "./reviewNotice";

const REQUEST_SENT: ReviewNotice = {
  kind: "requested",
  name: "Jordan Sample",
  answerBy: "2026-12-13",
};

beforeEach(() => {
  window.sessionStorage.clear();
});

describe("the notice left for the list of applications", () => {
  it("is returned once, and not a second time", () => {
    leaveReviewNotice(REQUEST_SENT);

    expect(takeReviewNotice()).toEqual(REQUEST_SENT);
    expect(takeReviewNotice()).toBeNull();
  });

  it("is null when none was left", () => {
    expect(takeReviewNotice()).toBeNull();
  });
});
