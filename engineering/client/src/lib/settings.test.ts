import { describe, expect, it } from "vitest";

import {
  centsToDollars,
  dollarsToCents,
  emailsLookValid,
  splitEmails,
} from "./settings";

describe("fees in dollars", () => {
  it("writes cents as dollars with two decimal places", () => {
    expect(centsToDollars(10000)).toBe("100.00");
    expect(centsToDollars(1050)).toBe("10.50");
    expect(centsToDollars(0)).toBe("0.00");
  });

  it("writes a null fee as an empty string", () => {
    expect(centsToDollars(null)).toBe("");
  });

  it("reads dollars typed with or without cents, spaces, or a dollar sign as cents", () => {
    expect(dollarsToCents("100")).toBe(10000);
    expect(dollarsToCents(" $100.5 ")).toBe(10050);
    expect(dollarsToCents("0.07")).toBe(7);
  });

  it("returns null for text that isn't an amount in dollars: empty, words, three decimal places, negative, or with a comma", () => {
    ["", "ten", "1.234", "-5", "1,000"].forEach((typed) =>
      expect(dollarsToCents(typed)).toBeNull(),
    );
  });

  it("reads a fee of $100,000.00, and returns null for a larger one", () => {
    expect(dollarsToCents("100000")).toBe(10_000_000);
    expect(dollarsToCents("100000.01")).toBeNull();
    expect(dollarsToCents("99999999999999999999")).toBeNull();
  });
});

describe("email lists", () => {
  it("splits a list of addresses on commas and drops the blanks", () => {
    expect(splitEmails(" a@ks.example, ,b@ks.example ")).toEqual([
      "a@ks.example",
      "b@ks.example",
    ]);
  });

  it("returns no addresses for an empty string", () => {
    expect(splitEmails("")).toEqual([]);
  });

  it("accepts a list of email addresses, or none, and refuses a list with one that is not an address", () => {
    expect(emailsLookValid(["a@ks.example", "b@ks.example"])).toBe(true);
    expect(emailsLookValid([])).toBe(true);
    expect(emailsLookValid(["a@ks.example", "not an address"])).toBe(false);
  });
});
