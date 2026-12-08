import { describe, expect, it } from "vitest";

import {
  centsToDollars,
  dollarsToCents,
  emailsLookValid,
  splitEmails,
} from "./settings";

describe("fees in dollars", () => {
  it("shows cents as dollars, and nothing for no fee", () => {
    expect(centsToDollars(10000)).toBe("100.00");
    expect(centsToDollars(1050)).toBe("10.50");
    expect(centsToDollars(0)).toBe("0.00");
    expect(centsToDollars(null)).toBe("");
  });

  it("reads what the user typed as cents", () => {
    expect(dollarsToCents("100")).toBe(10000);
    expect(dollarsToCents(" $100.5 ")).toBe(10050);
    expect(dollarsToCents("0.07")).toBe(7);
  });

  it("refuses what isn't an amount in dollars", () => {
    ["", "ten", "1.234", "-5", "1,000"].forEach((typed) =>
      expect(dollarsToCents(typed)).toBeNull(),
    );
  });

  it("takes a fee up to $100,000.00 and refuses a larger one", () => {
    expect(dollarsToCents("100000")).toBe(10_000_000);
    expect(dollarsToCents("100000.01")).toBeNull();
    expect(dollarsToCents("99999999999999999999")).toBeNull();
  });
});

describe("email lists", () => {
  it("splits addresses on commas and drops blanks", () => {
    expect(splitEmails(" a@ks.example, ,b@ks.example ")).toEqual([
      "a@ks.example",
      "b@ks.example",
    ]);
    expect(splitEmails("")).toEqual([]);
  });

  it("checks each address looks like one", () => {
    expect(emailsLookValid(["a@ks.example", "b@ks.example"])).toBe(true);
    expect(emailsLookValid([])).toBe(true);
    expect(emailsLookValid(["a@ks.example", "not an address"])).toBe(false);
  });
});
