import { render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { expectNoAxeViolations } from "src/tests/axe";
import { routeFetch } from "src/tests/fetch";
import { errorResponse, successResponse } from "src/tests/application";
import { HOLDER_ID, makeHolder } from "src/tests/verification";
import Page from "./page";

let queryString = "";
vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(queryString),
}));

const HOLDER_ROUTE = `GET /api/public/privilege-holders/${HOLDER_ID}`;

beforeEach(() => {
  vi.clearAllMocks();
  queryString = `id=${HOLDER_ID}`;
});

describe("a PA's public page", () => {
  it("shows the name, the state of qualifying license, and each privilege", async () => {
    routeFetch({
      [HOLDER_ROUTE]: successResponse(makeHolder({ name_suffix: "Jr." })),
    });
    const { container } = render(<Page />);

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "Jordan Sample Jr.",
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", {
        level: 2,
        name: "State of qualifying license",
      }),
    ).toBeInTheDocument();
    expect(screen.getByText("Kansas")).toBeInTheDocument();
    expect(
      screen
        .getAllByRole("heading", { level: 3 })
        .map((heading) => heading.textContent),
    ).toEqual(["Oklahoma", "Missouri", "Colorado"]);
    expect(screen.getByText("PA-OK-000001")).toBeInTheDocument();
    expect(screen.getByText("Oct 23, 2026")).toBeInTheDocument();
    expect(screen.getByText("Expires: Jun 30, 2027")).toBeInTheDocument();
    await expectNoAxeViolations(container);
  });

  it("shows an expired privilege as Expired, with no date", async () => {
    routeFetch({ [HOLDER_ROUTE]: successResponse(makeHolder()) });
    render(<Page />);

    const [, expiredMissouriCard] = await screen.findAllByRole("listitem");
    expect(
      within(expiredMissouriCard).getByText("Expired"),
    ).toBeInTheDocument();
    expect(
      within(expiredMissouriCard).queryByText(/Expired:/),
    ).not.toBeInTheDocument();
  });

  it("shows an inactive privilege as Inactive, with no reason and no date", async () => {
    routeFetch({ [HOLDER_ROUTE]: successResponse(makeHolder()) });
    render(<Page />);

    const [, , inactiveColoradoCard] = await screen.findAllByRole("listitem");
    expect(
      within(inactiveColoradoCard).getByText("Inactive"),
    ).toBeInTheDocument();
    expect(
      within(inactiveColoradoCard).queryByText(/Deactivated|Expire/),
    ).not.toBeInTheDocument();
  });

  it("links back to the results it was opened from, with the same search and page", async () => {
    queryString = `id=${HOLDER_ID}&first_name=Jordan&last_name=Sample&page=2`;
    routeFetch({ [HOLDER_ROUTE]: successResponse(makeHolder()) });
    render(<Page />);

    expect(
      await screen.findByRole("link", { name: "Back to results" }),
    ).toHaveAttribute(
      "href",
      "/verify?first_name=Jordan&last_name=Sample&page=2",
    );
  });

  it("links to a new search when the address has no search to go back to", async () => {
    routeFetch({ [HOLDER_ROUTE]: successResponse(makeHolder()) });
    render(<Page />);

    expect(
      await screen.findByRole("link", { name: "Look up another PA" }),
    ).toHaveAttribute("href", "/verify");
  });

  it.each([
    ["no PA has the id", "NOT_FOUND", 404],
    ["the id is malformed", "VALIDATION_ERROR", 422],
  ])(
    "says the PA could not be found when %s",
    async (_caseName, code, status) => {
      routeFetch({ [HOLDER_ROUTE]: errorResponse(code, status) });
      const { container } = render(<Page />);

      expect(
        await screen.findByRole("heading", {
          level: 1,
          name: "We couldn't find that PA",
        }),
      ).toBeInTheDocument();
      await expectNoAxeViolations(container);
    },
  );

  it("says the PA could not be found, without calling the API, when the address has no id", () => {
    queryString = "";
    const fetchSpy = routeFetch({});
    render(<Page />);

    expect(
      screen.getByRole("heading", { name: "We couldn't find that PA" }),
    ).toBeInTheDocument();
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("says there were too many searches when the API answers 429", async () => {
    routeFetch({ [HOLDER_ROUTE]: errorResponse("RATE_LIMITED", 429) });
    render(<Page />);

    expect(
      await screen.findByRole("heading", { name: "Too many searches" }),
    ).toBeInTheDocument();
  });

  it.each([
    ["the API fails", { [HOLDER_ROUTE]: errorResponse("INTERNAL_ERROR", 500) }],
    ["the API cannot be reached", {}],
  ])(
    "says the PA could not be looked up when %s",
    async (_caseName, routes) => {
      routeFetch(routes);
      render(<Page />);

      expect(
        await screen.findByText("We couldn't look that up. Try again later."),
      ).toBeInTheDocument();
    },
  );

  // Protects against updating a page that is no longer on screen.
  it.each([
    ["answers", { [HOLDER_ROUTE]: successResponse(makeHolder()) }],
    ["fails", {}],
  ])(
    "renders nothing when the lookup %s after the page is unmounted",
    async (_caseName, routes) => {
      const fetchSpy = routeFetch(routes);
      const { unmount, container } = render(<Page />);
      unmount();

      await waitFor(() => expect(fetchSpy).toHaveBeenCalled());
      await new Promise((resolve) => {
        setTimeout(resolve, 0);
      });

      expect(container).toBeEmptyDOMElement();
    },
  );
});
