import { afterEach, describe, expect, it, vi } from "vitest";

import {
  IDLE_LIMIT_MS,
  isIdle,
  lastRecordedActivity,
  recordActivity,
} from "./activity";

afterEach(() => {
  vi.restoreAllMocks();
  localStorage.clear();
});

describe("the record of a person's last input", () => {
  it("returns the time of the last input once one is recorded", () => {
    recordActivity(1_000);

    expect(lastRecordedActivity()).toBe(1_000);
  });

  it("has no last input before any is recorded", () => {
    expect(lastRecordedActivity()).toBeNull();
  });

  it("is idle once the limit has passed since the last input, and not a moment before", () => {
    recordActivity(1_000);

    expect(isIdle(1_000 + IDLE_LIMIT_MS - 1)).toBe(false);
    expect(isIdle(1_000 + IDLE_LIMIT_MS)).toBe(true);
  });

  it("is not idle when no input has been recorded", () => {
    expect(isIdle(Date.now())).toBe(false);
  });

  /** Makes the browser refuse to read or write its storage, as a private window can. */
  function makeBrowserBlockStorage() {
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("blocked");
    });
  }

  it("has no last input after one is recorded when the browser blocks storage", () => {
    makeBrowserBlockStorage();

    recordActivity(1_000);

    expect(lastRecordedActivity()).toBeNull();
  });

  it("is not idle once the limit has passed when the browser blocks storage", () => {
    makeBrowserBlockStorage();

    recordActivity(1_000);

    expect(isIdle(1_000 + IDLE_LIMIT_MS)).toBe(false);
  });
});
