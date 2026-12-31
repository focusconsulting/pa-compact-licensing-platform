import type { components } from "src/api/schema";
import { api, responseDataOrThrow } from "src/lib/api";

export type PractitionerRecord = components["schemas"]["PractitionerRecordOut"];
export type RecordApplication = components["schemas"]["RecordApplicationOut"];
export type RecordEvent = components["schemas"]["RecordEventOut"];

/** Loads one PA's record as a state's staff see it. Throws an `ApiError` whose code is `NOT_FOUND` for a PA with no tie to the state. */
export const loadPractitionerRecord = (
  stateCode: string,
  practitionerId: string,
) =>
  responseDataOrThrow(
    api.GET("/api/states/{state_code}/practitioners/{practitioner_id}", {
      params: {
        path: { state_code: stateCode, practitioner_id: practitionerId },
      },
    }),
  );
