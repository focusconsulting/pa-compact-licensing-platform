import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";

/** The page section under the second-level heading named `heading`. */
export function getSectionByHeading(heading: string | RegExp): HTMLElement {
  return screen
    .getByRole("heading", { level: 2, name: heading })
    .closest("section")!;
}

/** The text of every cell of `table`, one list for each row, the header row included. */
export function getCellTextsByRow(table: HTMLElement): (string | null)[][] {
  return Array.from(table.querySelectorAll("tr")).map((row) =>
    Array.from(row.children).map((cell) => cell.textContent),
  );
}

/** The text of each link in the error summary, with the address of the field the link leads to. */
export function getErrorSummaryLinksWithTargets(): (string | null)[][] {
  return within(screen.getByRole("alert"))
    .getAllByRole("link")
    .map((link) => [link.textContent, link.getAttribute("href")]);
}

/** Enters a date in the month, day and year inputs whose IDs start with `idPrefix`. */
export async function enterDateInFields(
  container: HTMLElement,
  idPrefix: string,
  [month, day, year]: [string, string, string],
) {
  await userEvent.selectOptions(
    container.querySelector(`#${idPrefix}Month`)!,
    month,
  );
  await userEvent.type(container.querySelector(`#${idPrefix}Day`)!, day);
  await userEvent.type(container.querySelector(`#${idPrefix}Year`)!, year);
}

/**
 * Gives every element a size. A dialog keeps keyboard focus inside itself and looks for
 * something visible to focus, and the test browser draws nothing, so without this the dialog
 * finds nothing to focus.
 */
export function giveEveryElementASize() {
  vi.spyOn(Element.prototype, "getClientRects").mockReturnValue([
    new DOMRect(0, 0, 1, 1),
  ] as unknown as DOMRectList);
}

/**
 * Records each link the page follows by clicking it in code, as a file download does, in place
 * of following it. Returns the list the links are added to, each as its address and its `target`.
 */
export function recordLinksFollowed(): { href: string; target: string }[] {
  const linksFollowed: { href: string; target: string }[] = [];
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(
    function recordLinkFollowed(this: HTMLAnchorElement) {
      linksFollowed.push({ href: this.href, target: this.target });
    },
  );
  return linksFollowed;
}
