import type { components } from "src/api/schema";

/**
 * Answers a story's API calls with fixed data, by method and path, such as
 * `"GET /api/me"`. A `Response` is answered as given, such as an error; any other value is
 * answered as the `data` of a success. A call it doesn't list goes on to the Prism mock. Returns a
 * function that restores `fetch`, for a story's `beforeEach`. Prism serves one example per
 * route, so a page that differs by who is signed in, or needs several rows, is
 * shown this way.
 */
export function stubApi(routes: Record<string, unknown>): () => void {
  const original = window.fetch;
  window.fetch = async (input, init) => {
    const request = input instanceof Request ? input : new Request(input, init);
    const route = `${request.method} ${new URL(request.url).pathname}`;
    if (!(route in routes)) return original(input, init);
    const answer = routes[route];
    // A Response's body can be read only once, so each call gets a copy.
    if (answer instanceof Response) return answer.clone();
    return Response.json({ data: answer });
  };
  return () => {
    window.fetch = original;
  };
}

/** An API error, `{ code, details }`, for `stubApi` to answer a call with. */
export function apiErrorResponse(code: string, status: number): Response {
  return Response.json({ code, details: [] }, { status });
}

type CurrentUser = components["schemas"]["CurrentUser"];

/** A signed-in user for `GET /api/me`; a PA unless overridden. */
export function currentUser(overrides: Partial<CurrentUser> = {}): CurrentUser {
  return {
    user_id: "8f14e45f-ceea-467f-a0e6-2b5c3d1a9e2b",
    email: "jordan.sample@example.com",
    given_name: "Jordan",
    family_name: "Sample",
    role: "licensee",
    state_code: null,
    is_active: true,
    permissions: ["manage_own_record"],
    ...overrides,
  };
}
