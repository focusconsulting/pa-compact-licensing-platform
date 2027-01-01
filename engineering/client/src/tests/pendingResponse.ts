import { act } from "@testing-library/react";

/**
 * Makes an answer for `routeFetch` that the test gives later. The request routed to
 * `waitForAnswer` stays unanswered until the test calls `answerWith` with the response.
 */
export function makePendingResponse() {
  let resolvePendingResponse: (response: Response) => void = () => {};
  const pendingResponse = new Promise<Response>((resolve) => {
    resolvePendingResponse = resolve;
  });
  return {
    waitForAnswer: () => pendingResponse,
    // A response's body can be read only once, so a copy is given and `response` can be used again.
    answerWith: (response: Response) =>
      resolvePendingResponse(response.clone()),
  };
}

/** Waits until the page has handled every answer it has already been given. */
export async function letAnsweredRequestsFinish() {
  await act(async () => {
    await new Promise((resolve) => {
      setTimeout(resolve, 0);
    });
  });
}
