import { describe, expect, it } from "vitest";

import { ApiError } from "src/lib/apiError";
import { problemFromApiError } from "./useChangeFormState";

describe("choosing the problem a change page shows when a change is refused", () => {
  const problemFromError = problemFromApiError({ CODE_INVALID: "codeInvalid" });

  it("returns codeInvalid for an API error with the code CODE_INVALID, which the page lists", () => {
    expect(problemFromError(new ApiError("CODE_INVALID"))).toBe("codeInvalid");
  });

  it("returns undefined for an API error with the code INTERNAL_ERROR, which the page doesn't list", () => {
    expect(problemFromError(new ApiError("INTERNAL_ERROR"))).toBeUndefined();
  });

  it("returns undefined for a failure that isn't an API error, such as a lost connection", () => {
    expect(problemFromError(new TypeError("Failed to fetch"))).toBeUndefined();
  });
});
