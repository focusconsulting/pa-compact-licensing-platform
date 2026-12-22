import type { components } from "src/api/schema";
import { api, responseDataOrThrow } from "src/lib/api";
import { ApiError } from "src/lib/apiError";
import type { StatusByKind } from "src/lib/status";

export type ApplicationRow = components["schemas"]["ApplicationRowOut"];

/** One list of a state's applications: the rows loaded, and how many the state has in all. */
export interface ApplicationList {
  rows: ApplicationRow[];
  total: number;
}

// The most the API returns at once. A state with more is told so on the page.
const PAGE_SIZE = 100;

async function loadList(
  path:
    | "/api/states/{state_code}/applications"
    | "/api/states/{state_code}/applications/decided",
  stateCode: string,
): Promise<ApplicationList> {
  const { data, error, response } = await api.GET(path, {
    params: {
      path: { state_code: stateCode },
      query: { page_size: PAGE_SIZE },
    },
  });
  if (!data) {
    throw new ApiError(error?.code ?? String(response.status), error?.details);
  }
  return { rows: data.data, total: data.page.total };
}

/** The applications a state has not decided, oldest first: submitted, or waiting on the PA. */
export const loadApplicationsToReview = (stateCode: string) =>
  loadList("/api/states/{state_code}/applications", stateCode);

/** The applications a state has decided and those withdrawn before a decision, newest first. */
export const loadDecidedApplications = (stateCode: string) =>
  loadList("/api/states/{state_code}/applications/decided", stateCode);

/** The address of the page where staff review one application. */
export const caseHref = (applicationId: string) =>
  `/applications/case?id=${applicationId}`;

export type ApplicationCase = components["schemas"]["ApplicationCaseOut"];
export type LicenseComparison = components["schemas"]["LicenseComparisonOut"];
export type FsmbLookup = components["schemas"]["FsmbLookupOut"];

/** Whether FSMB has a report on the PA that lists no license from this state under the number the PA gave. */
export const fsmbReportLacksClaimedNumber = (license: LicenseComparison) =>
  license.fsmb?.outcome === "found" &&
  !license.fsmb.licenses.some((reported) => reported.number_matches);
export type CertificationLookup =
  components["schemas"]["CertificationLookupOut"];
export type InformationRequest = components["schemas"]["InformationRequestOut"];
export type GroupVerification = components["schemas"]["GroupVerification"];

/** One application as the staff reviewing it see it. Throws an `ApiError` whose code is `NOT_FOUND` for an application the state does not have. */
export const loadApplicationCase = (stateCode: string, applicationId: string) =>
  responseDataOrThrow(
    api.GET("/api/states/{state_code}/applications/{application_id}", {
      params: {
        path: { state_code: stateCode, application_id: applicationId },
      },
    }),
  );

/** A link the browser can open to download one of a state's documents. It works for a few minutes. */
const loadDocumentLink = async (stateCode: string, documentId: string) =>
  (
    await responseDataOrThrow(
      api.GET("/api/states/{state_code}/documents/{document_id}/download", {
        params: { path: { state_code: stateCode, document_id: documentId } },
      }),
    )
  ).url;

/**
 * Saves one of a state's documents to the reader's computer. The link tells the browser to save
 * the file, so following it in this tab leaves the page on screen. A new tab opened after the
 * link arrives would be blocked as a popup by some browsers.
 */
export const downloadDocument = async (
  stateCode: string,
  documentId: string,
) => {
  const link = document.createElement("a");
  link.href = await loadDocumentLink(stateCode, documentId);
  link.click();
};

/** The status staff see on an application: the API's, or `incomplete` once the PA's time to answer the state has ended. */
export const statusForStaff = (
  application: ApplicationRow,
): StatusByKind["application"] =>
  application.is_incomplete ? "incomplete" : application.status;

/** The address of a PA's record. */
export const recordHref = (practitionerId: string) =>
  `/practitioners/record?id=${practitionerId}`;

/** The address of the page where staff ask the PA for more information on one application. */
export const requestHref = (applicationId: string) =>
  `/applications/case/request?id=${applicationId}`;

/** Sends the application back to its PA with a note saying what the state needs. Returns the application as the lists now show it. */
export const requestInformation = (
  stateCode: string,
  applicationId: string,
  note: string,
) =>
  responseDataOrThrow(
    api.POST(
      "/api/states/{state_code}/applications/{application_id}/information-requests",
      {
        params: {
          path: { state_code: stateCode, application_id: applicationId },
        },
        body: { note },
      },
    ),
  );

/** The address of the page where staff confirm that they want to withdraw one application. */
export const withdrawHref = (applicationId: string) =>
  `/applications/case/withdraw?id=${applicationId}`;

/** Withdraws an application whose PA did not send what the state asked for in time. Throws an `ApiError` whose code is `INVALID_TRANSITION` when the application is not incomplete. */
export const withdrawApplication = (stateCode: string, applicationId: string) =>
  responseDataOrThrow(
    api.POST(
      "/api/states/{state_code}/applications/{application_id}/withdraw",
      {
        params: {
          path: { state_code: stateCode, application_id: applicationId },
        },
      },
    ),
  );

export type DecisionBody = components["schemas"]["EligibilityDecisionCreate"];
export type Decision = DecisionBody["decision"];

/** Records a state's decision on an application. Returns the application as the lists now show it. Throws an `ApiError` with the API's code when the decision is refused. */
export const recordDecision = (
  stateCode: string,
  applicationId: string,
  body: DecisionBody,
) =>
  responseDataOrThrow(
    api.POST(
      "/api/states/{state_code}/applications/{application_id}/decision",
      {
        params: {
          path: { state_code: stateCode, application_id: applicationId },
        },
        body,
      },
    ),
  );

export type LicenseBody = components["schemas"]["LicenseIn"];
export type LicenseStatus = LicenseBody["state_reported_status"];

/** Records a license a state's staff entered from their own system as the state's record of it. Throws an `ApiError` whose code is `LINKED_TO_ANOTHER_PA` when the license already belongs to another PA. */
export const saveLicense = (stateCode: string, body: LicenseBody) =>
  responseDataOrThrow(
    api.PUT("/api/states/{state_code}/qualifying-licenses", {
      params: { path: { state_code: stateCode } },
      body,
    }),
  );
