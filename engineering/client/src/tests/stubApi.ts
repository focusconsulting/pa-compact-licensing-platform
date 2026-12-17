import type { components } from "src/api/schema";

/**
 * Answers a story's API calls with fixed data, by method and path, such as
 * `"GET /api/me"`. An answer is the response's `data`, or a whole `Response` for one that
 * carries more, such as a list's page. A call it doesn't list goes on to the Prism mock. Returns a
 * function that restores `fetch`, for a story's `beforeEach`. Prism serves one example per
 * route, so a page that differs by who is signed in, or needs several rows, is
 * shown this way.
 */
export function stubApi(routes: Record<string, unknown>): () => void {
  const original = window.fetch;
  window.fetch = async (input, init) => {
    const request = input instanceof Request ? input : new Request(input, init);
    const route = `${request.method} ${new URL(request.url).pathname}`;
    const answer = routes[route];
    if (answer instanceof Response) return answer.clone();
    if (route in routes) return Response.json({ data: answer });
    return original(input, init);
  };
  return () => {
    window.fetch = original;
  };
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
