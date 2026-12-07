import { screen, within } from "@testing-library/react";
import { expect } from "vitest";

export * from "src/tests/applicationData";

/** `{ data }`, as every API success answers. */
export function ok(data: unknown, status = 200) {
  return Response.json({ data }, { status });
}

/** `{ code, details }`, as every API error answers. */
export function failure(code: string, status = 409, details: string[] = []) {
  return Response.json({ code, details }, { status });
}

/** The error summary's links, once it shows under `heading`. */
export async function summaryLinks(heading: string) {
  const summary = await screen.findByRole("alert");
  expect(within(summary).getByRole("heading")).toHaveTextContent(heading);
  return within(summary)
    .getAllByRole("link")
    .map((link) => link.textContent);
}
