import { screen, within } from "@testing-library/react";
import { expect } from "vitest";

export * from "src/tests/applicationData";

/** Makes the API's answer to a call that succeeded: `{ data }`, with `status`. */
export function successResponse(data: unknown, status = 200) {
  return Response.json({ data }, { status });
}

/** Makes the API's answer to a call it refused: `{ code, details }`, with `status`. */
export function errorResponse(
  code: string,
  status = 409,
  details: string[] = [],
) {
  return Response.json({ code, details }, { status });
}

/** Waits for the error summary, checks that its heading is `heading`, and returns the text of each of its links. */
export async function errorSummaryLinks(heading: string) {
  const summary = await screen.findByRole("alert");
  expect(within(summary).getByRole("heading")).toHaveTextContent(heading);
  return within(summary)
    .getAllByRole("link")
    .map((link) => link.textContent);
}
