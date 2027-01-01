import type { components } from "src/api/schema";
import { api, responseDataOrThrow } from "src/lib/api";
import { type State, loadStates, nameOfState } from "src/lib/application";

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

/** A PA's record, with the names of the states it mentions. */
export interface RecordWithStates {
  record: PractitionerRecord;
  /** The state that decided the PA's latest application. Empty when the PA has sent none. */
  decidingStateName: string;
  /** Every state, to name the ones a notice on the record mentions. */
  states: State[];
}

/** Loads the record, and the name of the state that decided its application, which may not be the reader's own state. */
export async function loadRecordWithStates(
  stateCode: string,
  practitionerId: string,
): Promise<RecordWithStates> {
  const [record, states] = await Promise.all([
    loadPractitionerRecord(stateCode, practitionerId),
    loadStates(),
  ]);
  const decidingState = record.application?.state_code;
  return {
    record,
    decidingStateName: decidingState ? nameOfState(states, decidingState) : "",
    states,
  };
}

/** The address of the page where staff confirm that they want to rescind a PA's eligibility. */
export const rescindHref = (practitionerId: string) =>
  `/practitioners/record/rescind?id=${practitionerId}`;

/** Rescinds the eligibility the application gave its PA, which ends their privileges. Throws an `ApiError` whose code is `INVALID_TRANSITION` when the PA is not eligible through it. */
export const rescindEligibility = (
  stateCode: string,
  applicationId: string,
  reason: string,
) =>
  responseDataOrThrow(
    api.POST(
      "/api/states/{state_code}/applications/{application_id}/withdraw-eligibility",
      {
        params: {
          path: { state_code: stateCode, application_id: applicationId },
        },
        body: { reason },
      },
    ),
  );
