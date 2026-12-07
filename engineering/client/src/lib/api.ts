import createClient, { type Middleware } from "openapi-fetch";

import type { paths } from "src/api/schema";
import { getCurrentSession } from "src/lib/auth";

// When `NEXT_PUBLIC_API_BASE_URL` is unset, requests go to the page's own origin.
const BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "";

async function bearerToken(): Promise<string> {
  const session = await getCurrentSession();
  if (!session) {
    throw new Error("Not authenticated");
  }
  return `Bearer ${session.getIdToken().getJwtToken()}`;
}

const authorize: Middleware = {
  async onRequest({ request }) {
    request.headers.set("Authorization", await bearerToken());
    return request;
  },
};

/**
 * The API client, typed from the generated schema (ADR-0013). Each call
 * carries the current Cognito session's ID token, which the library refreshes
 * when it has expired.
 */
export const api = createClient<paths>({
  baseUrl: BASE_URL,
  // `fetch` is looked up on each call, not when this module loads, so a test's stubbed one answers.
  fetch: (request) => globalThis.fetch(request),
});
api.use(authorize);

/**
 * The same client with no session, for the routes under `/api/public/` that a
 * signed-out visitor calls. `api` would refuse them before sending.
 */
export const publicApi = createClient<paths>({
  baseUrl: BASE_URL,
  fetch: (request) => globalThis.fetch(request),
});

/** A failed call, with the API's error `code`, or the HTTP status when the body has none. */
export class ApiError extends Error {
  constructor(
    readonly code: string,
    readonly details: string[] = [],
  ) {
    super(code);
  }
}

interface Result<T> {
  data?: { data: T };
  error?: { code?: string; details?: string[] };
  response: Response;
}

/** The `data` of a successful call; a failed one throws an `ApiError`. */
export async function unwrap<T>(call: Promise<Result<T>>): Promise<T> {
  const { data, error, response } = await call;
  if (!data) {
    throw new ApiError(error?.code ?? String(response.status), error?.details);
  }
  return data.data;
}

/** Authenticated `fetch` for calls the typed client cannot make, such as non-JSON bodies. */
export async function authFetch(
  path: string,
  options?: RequestInit,
): Promise<Response> {
  const authorization = await bearerToken();
  return fetch(`${BASE_URL}${path}`, {
    ...options,
    headers: {
      ...options?.headers,
      Authorization: authorization,
    },
  });
}
