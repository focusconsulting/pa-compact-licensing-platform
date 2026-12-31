import { vi } from "vitest";

/** Answers every `fetch` with `body` as JSON and the given `status`. Returns the `fetch` spy, whose calls hold what was sent. */
export function answerFetch(body: unknown, status = 200) {
  return vi
    .mocked(globalThis.fetch)
    .mockImplementation(() => Promise.resolve(Response.json(body, { status })));
}

/** Returns the JSON body of each request `fetchSpy` saw for `route`, a method and path such as `"POST /api/me/documents"`. */
export async function requestBodiesSentTo(
  fetchSpy: ReturnType<typeof routeFetch>,
  route: string,
) {
  const requests = fetchSpy.mock.calls
    .map(([input]) => input as Request)
    .filter(
      (request) =>
        `${request.method} ${new URL(request.url).pathname}` === route,
    );
  return Promise.all(requests.map((request) => request.clone().json()));
}

/** What a routed `fetch` answers with: a response, or a function that makes one when the call arrives. */
type RouteAnswer = Response | (() => Response | Promise<Response>);

/**
 * Answers each `fetch` with what `routes` gives for its method and path, such as
 * `"POST /api/me/documents"`. A route given a list answers each call with the next item and
 * repeats the last one. A call to a route that is not listed rejects. Returns the `fetch` spy.
 */
export function routeFetch(
  routes: Record<string, RouteAnswer | RouteAnswer[]>,
) {
  const callCountByRoute: Record<string, number> = {};
  return vi.mocked(globalThis.fetch).mockImplementation(async (input, init) => {
    const request = input instanceof Request ? input : new Request(input, init);
    const route = `${request.method} ${new URL(request.url).pathname}`;
    const answers = routes[route];
    if (!answers) {
      throw new Error(`fetch not routed: ${route}`);
    }
    const answersInOrder = Array.isArray(answers) ? answers : [answers];
    const callsSoFar = callCountByRoute[route] ?? 0;
    callCountByRoute[route] = callsSoFar + 1;
    const answer =
      answersInOrder[Math.min(callsSoFar, answersInOrder.length - 1)];
    return typeof answer === "function" ? answer() : answer.clone();
  });
}
