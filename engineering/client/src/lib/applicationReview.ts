import type { components } from "src/api/schema";
import { api } from "src/lib/api";
import { ApiError } from "src/lib/apiError";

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

/** The applications a state has decided, newest decision first. */
export const loadDecidedApplications = (stateCode: string) =>
  loadList("/api/states/{state_code}/applications/decided", stateCode);

/** The address of the page where staff review one application. */
export const caseHref = (applicationId: string) =>
  `/applications/case?id=${applicationId}`;
