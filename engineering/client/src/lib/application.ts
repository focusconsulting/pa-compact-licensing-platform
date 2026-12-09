import type { components } from "src/api/schema";
import { api } from "src/lib/api";

export type Application = components["schemas"]["ApplicationOut"];
export type Attestation = components["schemas"]["AttestationOut"];
export type Profile = components["schemas"]["ProfileOut"];
export type ProfileUpdate = components["schemas"]["ProfileUpdate"];
export type ApplicationUpdate = components["schemas"]["ApplicationUpdate"];
export type State = components["schemas"]["StateOut"];
export type Dashboard = components["schemas"]["Dashboard"];

/** A failed API call. `code` is the API's error code, or the HTTP status when the response body has none. */
export class ApplicationError extends Error {
  constructor(
    readonly code: string,
    readonly details: string[] = [],
  ) {
    super(code);
  }
}

/** What the API client resolves a call to: the response body on success, or the error body. */
interface ApiCallResult<T> {
  data?: { data: T };
  error?: { code?: string; details?: string[] };
  response: Response;
}

/** Throws an `ApplicationError` when the call failed. */
async function responseDataOrThrow<T>(
  apiCall: Promise<ApiCallResult<T>>,
): Promise<T> {
  const { data, error, response } = await apiCall;
  if (!data) {
    throw new ApplicationError(
      error?.code ?? String(response.status),
      error?.details,
    );
  }
  return data.data;
}

/** The statuses in which the PA can still change their answers. */
const EDITABLE_STATUSES = new Set<Application["status"]>([
  "draft",
  "info_requested",
]);

/** The application the application form edits. */
export function findEditableApplication(applications: Application[]) {
  return applications.find((application) =>
    EDITABLE_STATUSES.has(application.status),
  );
}

/** Loads the signed-in PA's applications, newest first. */
export const loadApplications = () =>
  responseDataOrThrow(api.GET("/api/me/applications"));

/** Loads the signed-in PA's profile. */
export const loadProfile = () =>
  responseDataOrThrow(api.GET("/api/me/profile"));

/** Saves the profile fields given; a field left out keeps its value. */
export const saveProfile = (profileUpdate: ProfileUpdate) =>
  responseDataOrThrow(api.PATCH("/api/me/profile", { body: profileUpdate }));

/** Loads every state, each with whether it takes applications. */
export const loadStates = () =>
  responseDataOrThrow(api.GET("/api/public/states"));

/**
 * Returns the name of the state with this two-letter code. `states` lists every state, so a code
 * that is not in it is a bug, and this throws instead of showing the code.
 */
export function nameOfState(states: State[], stateCode: string) {
  const state = states.find((candidate) => candidate.code === stateCode);
  if (!state) throw new Error(`No state ${stateCode}`);
  return state.name;
}

/** Loads the statements a PA must accept to apply (the API calls them participation attestations), in the order to show them. */
export const loadAttestations = () =>
  responseDataOrThrow(
    api.GET("/api/public/attestations", {
      params: { query: { applies_to: "participation" } },
    }),
  );

/** Starts a draft application. `sqlStateCode` is the PA's state of qualifying license, which must be taking applications. */
export const startApplication = (sqlStateCode: string) =>
  responseDataOrThrow(
    api.POST("/api/me/applications", {
      body: { sql_state_code: sqlStateCode },
    }),
  );

/** Saves answers on a draft, or on an application the state asked for more information on. */
export const saveApplication = (
  applicationId: string,
  applicationUpdate: ApplicationUpdate,
) =>
  responseDataOrThrow(
    api.PATCH("/api/me/applications/{application_id}", {
      params: { path: { application_id: applicationId } },
      body: applicationUpdate,
    }),
  );

/** Records that the PA accepted this version of an attestation. */
export const acceptAttestation = (
  applicationId: string,
  attestationCode: string,
  attestationVersion: number,
) =>
  responseDataOrThrow(
    api.POST("/api/me/applications/{application_id}/attestations", {
      params: { path: { application_id: applicationId } },
      body: { code: attestationCode, version: attestationVersion },
    }),
  );

/**
 * Submits the application, or resubmits it. `swornName` is the name the PA typed under the sworn
 * statement, and `documentIds` are the uploads a resubmission sends with it.
 */
export const submitApplication = (
  applicationId: string,
  swornName: string,
  documentIds: string[] = [],
) =>
  responseDataOrThrow(
    api.POST("/api/me/applications/{application_id}/submit", {
      params: { path: { application_id: applicationId } },
      body: { sworn: true, sworn_name: swornName, document_ids: documentIds },
    }),
  );

/** Loads the PA's uploaded documents that are not yet part of an application. A resubmission sends them. */
export const loadUnattachedDocuments = () =>
  responseDataOrThrow(api.GET("/api/me/documents/unattached"));

/**
 * Returns whether the PA accepted this attestation, at its current version, on this application.
 * After the state asks for more information, the API lists only the attestations accepted since
 * it asked, so the PA accepts each again before resubmitting.
 */
export function hasAcceptedAttestation(
  application: Application,
  attestation: Attestation,
) {
  return application.attestations.some(
    (accepted) =>
      accepted.code === attestation.code &&
      accepted.version === attestation.version,
  );
}

/** Loads the signed-in PA's license, applications, privileges, and next step. */
export const loadDashboard = () =>
  responseDataOrThrow(api.GET("/api/me/dashboard"));

/** Withdraws an application the state has received and not yet decided. */
export const withdrawApplication = (applicationId: string) =>
  responseDataOrThrow(
    api.POST("/api/me/applications/{application_id}/withdraw", {
      params: { path: { application_id: applicationId } },
    }),
  );
