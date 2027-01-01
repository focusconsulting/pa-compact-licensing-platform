import { beforeEach, describe, expect, it, vi } from "vitest";

import { makeProfile, successResponse } from "src/tests/application";
import { requestBodiesSentTo, routeFetch } from "src/tests/fetch";
import { signInAsPa } from "src/tests/signIn";
import { confirmEmailChange, formatPhone, requestEmailChange } from "./profile";

vi.mock("src/lib/auth");
vi.mock("src/contexts/AuthContext");

const NEW_EMAIL = "jordan.new@example.com";
const REQUEST_CHANGE_ROUTE = "POST /api/me/email-change";
const CONFIRM_CHANGE_ROUTE = "POST /api/me/email-change/confirm";

beforeEach(() => signInAsPa());

describe("formatting a telephone number", () => {
  it("returns (785) 555-0100 for 7855550100, the 10 digits the API stores", () => {
    expect(formatPhone("7855550100")).toBe("(785) 555-0100");
  });
});

describe("asking the API to change the PA's email address", () => {
  const emailChangeAwaitingCode = {
    new_email: NEW_EMAIL,
    requested_at: "2026-12-16T15:00:00Z",
  };

  it("sends the new address", async () => {
    const fetchSpy = routeFetch({
      [REQUEST_CHANGE_ROUTE]: successResponse(emailChangeAwaitingCode, 202),
    });

    await requestEmailChange(NEW_EMAIL);

    expect(await requestBodiesSentTo(fetchSpy, REQUEST_CHANGE_ROUTE)).toEqual([
      { email: NEW_EMAIL },
    ]);
  });

  it("returns the change the API holds until the emailed code is entered", async () => {
    routeFetch({
      [REQUEST_CHANGE_ROUTE]: successResponse(emailChangeAwaitingCode, 202),
    });

    expect(await requestEmailChange(NEW_EMAIL)).toEqual(
      emailChangeAwaitingCode,
    );
  });
});

describe("confirming a change of email address with the emailed code", () => {
  const profileWithNewEmail = makeProfile({ email: NEW_EMAIL });

  it("sends the code", async () => {
    const fetchSpy = routeFetch({
      [CONFIRM_CHANGE_ROUTE]: successResponse(profileWithNewEmail),
    });

    await confirmEmailChange("042917");

    expect(await requestBodiesSentTo(fetchSpy, CONFIRM_CHANGE_ROUTE)).toEqual([
      { code: "042917" },
    ]);
  });

  it("returns the profile with the new address, as the API answers it", async () => {
    routeFetch({
      [CONFIRM_CHANGE_ROUTE]: successResponse(profileWithNewEmail),
    });

    expect(await confirmEmailChange("042917")).toEqual(profileWithNewEmail);
  });
});
