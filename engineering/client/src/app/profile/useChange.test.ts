import { describe, expect, it } from "vitest";

import { ApiError } from "src/lib/apiError";
import { apiErrorFix } from "./useChange";

describe("apiErrorFix", () => {
  const fixFor = apiErrorFix({ CODE_INVALID: "codeInvalid" });

  it("returns the fix for an API error code it lists", () => {
    expect(fixFor(new ApiError("CODE_INVALID"))).toBe("codeInvalid");
  });

  it("returns nothing for an API error code it doesn't list", () => {
    expect(fixFor(new ApiError("INTERNAL_ERROR"))).toBeUndefined();
  });

  it("returns nothing for a failure that isn't an API error, such as a lost connection", () => {
    expect(fixFor(new TypeError("Failed to fetch"))).toBeUndefined();
  });
});
