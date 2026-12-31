import type { components } from "src/api/schema";

/**
 * Replaces `fetch` in a Storybook story so that the story's API calls get fixed data. `routes`
 * gives the answer for each method and path, such as `"GET /api/me"`. A call `routes` doesn't
 * list goes on to the mock API server Storybook uses, which serves one example per route, so a
 * page that differs by who is signed in, or needs several rows, is shown this way. Returns a
 * function that restores `fetch`, for a story's `beforeEach`.
 */
export function stubApi(routes: Record<string, unknown>): () => void {
  const original = window.fetch;
  window.fetch = async (input, init) => {
    const request = input instanceof Request ? input : new Request(input, init);
    const route = `${request.method} ${new URL(request.url).pathname}`;
    if (route in routes) return Response.json({ data: routes[route] });
    return original(input, init);
  };
  return () => {
    window.fetch = original;
  };
}

type CurrentUser = components["schemas"]["CurrentUser"];

/** Makes a signed-in user for `GET /api/me`: the PA Jordan Sample, unless `overrides` says otherwise. */
export function makeCurrentUser(
  overrides: Partial<CurrentUser> = {},
): CurrentUser {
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
