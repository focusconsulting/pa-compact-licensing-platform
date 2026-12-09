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

const queryParams = (query: string) => new URLSearchParams(query);

describe("searchHolders", () => {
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

  it("throws a VerificationError with the response's status", async () => {
    answerFetch({ code: "RATE_LIMITED", details: [] }, 429);

    await expect(
      searchHolders({ privilege_number: "PA-OK-000001" }, 1),
    ).rejects.toEqual(new VerificationError(429));
  });
});

describe("loadHolder", () => {
  it("returns the PA's public record", async () => {
    const fetchSpy = answerFetch({ data: makeHolder() });

    const loaded = await loadHolder(HOLDER_ID);

    const [request] = fetchSpy.mock.calls[0] as [Request];
    expect(request.url).toBe(
      `http://api.test/api/public/privilege-holders/${HOLDER_ID}`,
    );
    expect(loaded).toEqual(makeHolder());
  });

  it("throws a VerificationError with the response's status", async () => {
    answerFetch({ code: "NOT_FOUND", details: [] }, 404);

    await expect(loadHolder(HOLDER_ID)).rejects.toEqual(
      new VerificationError(404),
    );
  });
});

describe("searchFromQueryParams", () => {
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
    expect(searchFromQueryParams(queryParams(query))).toEqual(search);
  });
});

describe("pageNumberFromQueryParams", () => {
  it.each([
    ["page=3", 3],
    ["", 1],
    ["page=0", 1],
    ["page=1.5", 1],
    ["page=two", 1],
  ])("reads %j as page %i", (query, page) => {
    expect(pageNumberFromQueryParams(queryParams(query))).toBe(page);
  });
});

describe("searchToQueryString", () => {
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

describe("fullName", () => {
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
