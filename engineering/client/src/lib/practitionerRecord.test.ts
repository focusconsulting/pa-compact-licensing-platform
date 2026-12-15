import type { CognitoUserSession } from "amazon-cognito-identity-js";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { getCurrentSession } from "src/lib/auth";
import { loadPractitionerRecord } from "src/lib/practitionerRecord";
import { successResponse } from "src/tests/application";
import { routeFetch } from "src/tests/fetch";
import { practitionerRecord } from "src/tests/practitionerRecord";

vi.mock("src/lib/auth");

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(getCurrentSession).mockResolvedValue({
    getIdToken: () => ({ getJwtToken: () => "valid-token" }),
  } as CognitoUserSession);
});

describe("loading a PA's record", () => {
  it("returns the record the API gives for the state and PA", async () => {
    routeFetch({
      "GET /api/states/KS/practitioners/5f2c8e1a":
        successResponse(practitionerRecord()),
    });

    expect(await loadPractitionerRecord("KS", "5f2c8e1a")).toEqual(
      practitionerRecord(),
    );
  });
});
