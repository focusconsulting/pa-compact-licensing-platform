import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { expectNoAxeViolations } from "src/tests/axe";
import { routeFetch } from "src/tests/fetch";
import {
  letAnsweredRequestsFinish,
  makePendingResponse,
} from "src/tests/pendingResponse";
import {
  makeHolderSummary,
  searchResultsResponse,
} from "src/tests/verification";
import Page from "./page";

const routerPush = vi.fn();
let queryString = "";
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: routerPush }),
  useSearchParams: () => new URLSearchParams(queryString),
}));

const SEARCH_ROUTE = "GET /api/public/privilege-holders";

beforeEach(() => {
  vi.clearAllMocks();
  queryString = "";
});

describe("the public verification page", () => {
  it("shows only the search form, and does not call the API, when the address has no search", async () => {
    const fetchSpy = routeFetch({});
    const { container } = render(<Page />);

    expect(
      screen.getByRole("heading", {
        level: 1,
        name: "Look up a Compact Privilege",
      }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("heading", { level: 2 })).toBeNull();
    expect(fetchSpy).not.toHaveBeenCalled();
    await expectNoAxeViolations(container);
  });

  it("navigates to the search's address when the form is submitted", async () => {
    render(<Page />);

    await userEvent.type(
      screen.getByRole("textbox", { name: /First name/ }),
      "Jordan",
    );
    await userEvent.type(
      screen.getByRole("textbox", { name: /Last name/ }),
      "Sample",
    );
    await userEvent.click(screen.getByRole("button", { name: "Search" }));

    expect(routerPush).toHaveBeenCalledWith(
      "/verify?first_name=Jordan&last_name=Sample",
    );
  });

  it("requests and shows the results of the search in the address, and fills the form with it", async () => {
    queryString = "first_name=Jordan&last_name=Sample";
    const fetchSpy = routeFetch({
      [SEARCH_ROUTE]: searchResultsResponse([makeHolderSummary()]),
    });
    const { container } = render(<Page />);

    expect(
      await screen.findByRole("link", { name: "Jordan Sample" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("textbox", { name: /First name/ }),
    ).toHaveDisplayValue("Jordan");
    const [request] = fetchSpy.mock.calls[0] as [Request];
    expect(new URL(request.url).search).toBe(
      "?first_name=Jordan&last_name=Sample&page=1",
    );
    await expectNoAxeViolations(container);
  });

  it("requests the page of results named in the address", async () => {
    queryString = "privilege_number=PA-OK-000001&page=2";
    const fetchSpy = routeFetch({
      [SEARCH_ROUTE]: searchResultsResponse([makeHolderSummary()], 60, 2),
    });
    render(<Page />);

    await screen.findByRole("link", { name: "Jordan Sample" });
    const [request] = fetchSpy.mock.calls[0] as [Request];
    expect(new URL(request.url).searchParams.get("page")).toBe("2");
  });

  it("navigates to page 3 of the same search when Next is clicked on page 2", async () => {
    queryString = "privilege_number=PA-OK-000001&page=2";
    routeFetch({
      [SEARCH_ROUTE]: searchResultsResponse([makeHolderSummary()], 60, 2),
    });
    render(<Page />);

    await userEvent.click(await screen.findByRole("button", { name: /Next/ }));

    expect(routerPush).toHaveBeenCalledWith(
      "/verify?privilege_number=PA-OK-000001&page=3",
    );
  });

  it("says there were too many searches, and keeps the form filled, when the API answers 429", async () => {
    queryString = "first_name=Jordan&last_name=Sample";
    routeFetch({
      [SEARCH_ROUTE]: Response.json(
        { code: "RATE_LIMITED", details: [] },
        { status: 429 },
      ),
    });
    const { container } = render(<Page />);

    expect(
      await screen.findByRole("heading", { name: "Too many searches" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("textbox", { name: /Last name/ }),
    ).toHaveDisplayValue("Sample");
    expect(screen.queryByText(/Results/)).toBeNull();
    await expectNoAxeViolations(container);
  });

  it("says the search could not be made when the API cannot be reached", async () => {
    queryString = "first_name=Jordan&last_name=Sample";
    routeFetch({});
    render(<Page />);

    expect(
      await screen.findByText("We couldn't look that up. Try again later."),
    ).toBeInTheDocument();
  });

  it("replaces one search's results when the address changes to another search", async () => {
    queryString = "first_name=Jordan&last_name=Sample";
    routeFetch({
      [SEARCH_ROUTE]: [
        searchResultsResponse([makeHolderSummary()]),
        searchResultsResponse([makeHolderSummary({ last_name: "Other" })]),
      ],
    });
    const { rerender } = render(<Page />);
    await screen.findByRole("link", { name: "Jordan Sample" });

    queryString = "first_name=Jordan&last_name=Other";
    rerender(<Page />);

    expect(screen.queryByRole("link", { name: "Jordan Sample" })).toBeNull();
    expect(
      await screen.findByRole("link", { name: "Jordan Other" }),
    ).toBeInTheDocument();
  });

  it("clears the results when the visitor switches the kind of search, until they search again", async () => {
    queryString = "first_name=Jordan&last_name=Sample";
    routeFetch({
      [SEARCH_ROUTE]: searchResultsResponse([makeHolderSummary()]),
    });
    render(<Page />);
    await screen.findByRole("link", { name: "Jordan Sample" });

    await userEvent.click(
      screen.getByRole("radio", { name: "Compact Privilege number" }),
    );

    expect(screen.queryByRole("link", { name: "Jordan Sample" })).toBeNull();
    expect(screen.queryByRole("heading", { level: 2 })).toBeNull();

    await userEvent.click(screen.getByRole("radio", { name: "Name" }));
    await userEvent.click(screen.getByRole("button", { name: "Search" }));

    expect(
      screen.getByRole("link", { name: "Jordan Sample" }),
    ).toBeInTheDocument();
  });

  // Protects against an earlier search, answered late, replacing the results of a later one.
  it.each([
    ["is answered", searchResultsResponse([makeHolderSummary()])],
    [
      "fails",
      Response.json({ code: "INTERNAL_ERROR", details: [] }, { status: 500 }),
    ],
  ])(
    "keeps showing the results of the search for Riley Example, with no error, when the earlier search for Jordan Sample %s after it",
    async (_howTheEarlierSearchEnds, earlierSearchAnswer) => {
      const earlierSearch = makePendingResponse();
      routeFetch({
        [SEARCH_ROUTE]: [
          earlierSearch.waitForAnswer,
          searchResultsResponse([
            makeHolderSummary({ first_name: "Riley", last_name: "Example" }),
          ]),
        ],
      });
      queryString = "first_name=Jordan&last_name=Sample";
      const { rerender } = render(<Page />);
      queryString = "first_name=Riley&last_name=Example";
      rerender(<Page />);
      await screen.findByRole("link", { name: "Riley Example" });

      earlierSearch.answerWith(earlierSearchAnswer);
      await letAnsweredRequestsFinish();

      expect(
        screen.getByRole("link", { name: "Riley Example" }),
      ).toBeInTheDocument();
      expect(screen.queryByRole("link", { name: "Jordan Sample" })).toBeNull();
      expect(
        screen.queryByText("We couldn't look that up. Try again later."),
      ).toBeNull();
    },
  );
});
