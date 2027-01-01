import { beforeEach, describe, expect, it, vi } from "vitest";

import { loadPractitionerRecord } from "src/lib/practitionerRecord";
import { successResponse } from "src/tests/application";
import { PRACTITIONER_ID } from "src/tests/applicationReview";
import { routeFetch } from "src/tests/fetch";
import { makePractitionerRecord } from "src/tests/practitionerRecord";
import { answerCurrentSessionAsSignedIn } from "src/tests/signIn";

vi.mock("src/lib/auth");

beforeEach(() => {
  vi.clearAllMocks();
  answerCurrentSessionAsSignedIn();
});

describe("loading a PA's record", () => {
  it("returns the record the API gives for the state and PA", async () => {
    routeFetch({
      [`GET /api/states/KS/practitioners/${PRACTITIONER_ID}`]: successResponse(
        makePractitionerRecord(),
      ),
    });

    expect(await loadPractitionerRecord("KS", PRACTITIONER_ID)).toEqual(
      makePractitionerRecord(),
    );
  });
});
