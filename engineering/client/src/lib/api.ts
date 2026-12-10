import createClient, { type Middleware } from "openapi-fetch";

import type { paths } from "src/api/schema";
import { getCurrentSession } from "src/lib/auth";

// When `NEXT_PUBLIC_API_BASE_URL` is unset, requests go to the page's own origin.
const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "";

async function bearerToken(): Promise<string> {
  const session = await getCurrentSession();
  if (!session) {
    throw new Error("Not authenticated");
  }
  return `Bearer ${session.getIdToken().getJwtToken()}`;
}

const addAuthorizationHeader: Middleware = {
  async onRequest({ request }) {
    request.headers.set("Authorization", await bearerToken());
    return request;
  },
};

/**
 * The API client, typed from the generated schema (ADR-0013). Each call
 * carries the signed-in user's ID token from Cognito, which the Cognito
 * library refreshes when it has expired.
 */
export const api = createClient<paths>({
  baseUrl: API_BASE_URL,
  // `fetch` is looked up on each call, not when this module loads, so a test's stubbed one answers.
  fetch: (request) => globalThis.fetch(request),
});
api.use(addAuthorizationHeader);

/**
 * The same client without the ID token, for the routes under `/api/public/`
 * that a signed-out visitor calls. `api` throws before sending when no one is
 * signed in.
 */
export const publicApi = createClient<paths>({
  baseUrl: API_BASE_URL,
  fetch: (request) => globalThis.fetch(request),
});

/** A failed API call. `code` is the API's error code, or the HTTP status when the response body has none. */
export class ApiError extends Error {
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

/** Returns the `data` of a successful call, and throws an `ApiError` when the call failed. */
export async function responseDataOrThrow<T>(
  apiCall: Promise<ApiCallResult<T>>,
): Promise<T> {
  const { data, error, response } = await apiCall;
  if (!data) {
    throw new ApiError(error?.code ?? String(response.status), error?.details);
  }
  return data.data;
}

/** Calls `fetch` on an API path with the signed-in user's ID token, for calls the typed client cannot make, such as non-JSON bodies. */
export async function authFetch(
  path: string,
  options?: RequestInit,
): Promise<Response> {
  const authorization = await bearerToken();
  return fetch(`${API_BASE_URL}${path}`, {
    ...options,
    headers: {
      ...options?.headers,
      Authorization: authorization,
    },
  });
}
