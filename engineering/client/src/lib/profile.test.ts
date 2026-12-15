import { describe, expect, it } from "vitest";

import { formatPhone } from "./profile";

describe("formatPhone", () => {
  it("shows the 10 digits the API stores as a US phone number", () => {
    expect(formatPhone("7855550100")).toBe("(785) 555-0100");
  });
});
