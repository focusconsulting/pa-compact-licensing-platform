import { describe, expect, it } from "vitest";

import { answerFetch } from "src/tests/fetch";
import {
  HOLDER_ID,
  makeHolder,
  makeHolderSummary,
} from "src/tests/verification";
import {
  VerificationError,
  fullName,
  loadHolder,
  pageNumberFromQueryParams,
  searchFromQueryParams,
  searchHolders,
  searchToQueryString,
} from "./verification";

/** Parses the query string `query`, as the page reads it from its address. */
const parseQueryString = (query: string) => new URLSearchParams(query);

describe("searching for PAs who hold a Compact Privilege", () => {
  it("requests one page of a search, with no Authorization header", async () => {
    const fetchSpy = answerFetch({
      data: [makeHolderSummary()],
      page: { number: 2, size: 25, total: 26 },
    });

    const result = await searchHolders(
      { first_name: "Jordan", last_name: "Sample" },
      2,
    );

    const [request] = fetchSpy.mock.calls[0] as [Request];
    expect(request.url).toBe(
      "http://api.test/api/public/privilege-holders?first_name=Jordan&last_name=Sample&page=2",
    );
    expect(request.headers.has("Authorization")).toBe(false);
    expect(result).toEqual({
      data: [makeHolderSummary()],
      page: { number: 2, size: 25, total: 26 },
    });
  });

  it("throws a VerificationError with status 429 when the API answers 429", async () => {
    answerFetch({ code: "RATE_LIMITED", details: [] }, 429);

    await expect(
      searchHolders({ privilege_number: "PA-OK-000001" }, 1),
    ).rejects.toEqual(new VerificationError(429));
  });
});

describe("loading one PA's public record", () => {
  it("requests the PA by ID and returns their public record", async () => {
    const fetchSpy = answerFetch({ data: makeHolder() });

    const loaded = await loadHolder(HOLDER_ID);

    const [request] = fetchSpy.mock.calls[0] as [Request];
    expect(request.url).toBe(
      `http://api.test/api/public/privilege-holders/${HOLDER_ID}`,
    );
    expect(loaded).toEqual(makeHolder());
  });

  it("throws a VerificationError with status 404 when the API answers 404", async () => {
    answerFetch({ code: "NOT_FOUND", details: [] }, 404);

    await expect(loadHolder(HOLDER_ID)).rejects.toEqual(
      new VerificationError(404),
    );
  });
});

describe("reading a search from the address", () => {
  it.each([
    [
      "first_name=Jordan&last_name=Sample",
      { first_name: "Jordan", last_name: "Sample" },
    ],
    ["privilege_number=PA-OK-000001", { privilege_number: "PA-OK-000001" }],
    ["first_name=Jordan", null],
    ["last_name=Sample", null],
    ["", null],
  ])("reads %j as %j", (query, search) => {
    expect(searchFromQueryParams(parseQueryString(query))).toEqual(search);
  });
});

describe("reading the page number from the address", () => {
  it.each([
    ["page=3", 3],
    ["", 1],
    ["page=0", 1],
    ["page=1.5", 1],
    ["page=two", 1],
  ])("reads %j as page %i", (query, page) => {
    expect(pageNumberFromQueryParams(parseQueryString(query))).toBe(page);
  });
});

describe("writing a search to the address", () => {
  it("leaves the page out of the query string for the first page", () => {
    expect(
      searchToQueryString({ first_name: "Jordan", last_name: "Sample" }),
    ).toBe("first_name=Jordan&last_name=Sample");
  });

  it("adds the page to the query string for a later page", () => {
    expect(searchToQueryString({ privilege_number: "PA-OK-000001" }, 2)).toBe(
      "privilege_number=PA-OK-000001&page=2",
    );
  });
});

describe("a PA's full name", () => {
  it("ends with the suffix when the PA has one", () => {
    expect(fullName(makeHolderSummary({ name_suffix: "Jr." }))).toBe(
      "Jordan Sample Jr.",
    );
  });

  it("is the first and last name when the PA has no suffix", () => {
    expect(fullName(makeHolderSummary({ name_suffix: null }))).toBe(
      "Jordan Sample",
    );
  });
});
