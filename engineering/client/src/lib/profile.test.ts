import { beforeEach, describe, expect, it, vi } from "vitest";

import { makeProfile, successResponse } from "src/tests/application";
import { requestBodiesSentTo, routeFetch } from "src/tests/fetch";
import { signInAsPa } from "src/tests/profile";
import { confirmEmailChange, formatPhone, requestEmailChange } from "./profile";

vi.mock("src/lib/auth");
vi.mock("src/contexts/AuthContext");

beforeEach(() => signInAsPa());

describe("formatPhone", () => {
  it("shows the 10 digits the API stores as a US phone number", () => {
    expect(formatPhone("7855550100")).toBe("(785) 555-0100");
  });
});

describe("requestEmailChange", () => {
  it("sends the new address and returns the waiting request", async () => {
    const waiting = {
      new_email: "jordan.new@example.com",
      requested_at: "2026-12-16T15:00:00Z",
    };
    const spy = routeFetch({
      "POST /api/me/email-change": successResponse(waiting, 202),
    });

    expect(await requestEmailChange("jordan.new@example.com")).toEqual(waiting);
    expect(await requestBodiesSentTo(spy, "POST /api/me/email-change")).toEqual(
      [{ email: "jordan.new@example.com" }],
    );
  });
});

describe("confirmEmailChange", () => {
  it("sends the code and returns the changed profile", async () => {
    const profile = makeProfile({ email: "jordan.new@example.com" });
    const spy = routeFetch({
      "POST /api/me/email-change/confirm": successResponse(profile),
    });

    expect(await confirmEmailChange("042917")).toEqual(profile);
    expect(
      await requestBodiesSentTo(spy, "POST /api/me/email-change/confirm"),
    ).toEqual([{ code: "042917" }]);
  });
});
