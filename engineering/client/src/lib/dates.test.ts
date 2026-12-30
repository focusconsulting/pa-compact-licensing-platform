import { describe, expect, it } from "vitest";

import { formatDate, isRealDate } from "./dates";

describe("formatting a date for display", () => {
  it("formats 2026-10-20 as Oct 20, 2026", () => {
    expect(formatDate("2026-10-20")).toBe("Oct 20, 2026");
  });

  // A date with no time is midnight UTC, which is still the day before in a US time zone.
  it("formats a date with no time as that calendar day, not the day before", () => {
    expect(formatDate("2026-01-01")).toBe("Jan 1, 2026");
  });

  it("formats a timestamp as its date, leaving out the time", () => {
    expect(formatDate("2026-10-20T12:00:00Z")).toBe("Oct 20, 2026");
  });
});

describe("checking that a date exists", () => {
  it("accepts 2026-10-20", () => {
    expect(isRealDate("2026-10-20")).toBe(true);
  });

  it("rejects February 31, a day that doesn't exist", () => {
    expect(isRealDate("2026-02-31")).toBe(false);
  });

  it("rejects day 99, which gives no date at all", () => {
    expect(isRealDate("2026-10-99")).toBe(false);
  });

  it("rejects a year of two digits", () => {
    expect(isRealDate("26-10-20")).toBe(false);
  });
});
