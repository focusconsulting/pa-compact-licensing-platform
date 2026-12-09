"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import AlertBanner from "src/components/AlertBanner";
import PageHeading from "src/components/PageHeading";
import VerifyResults from "src/components/VerifyResults";
import VerifySearchForm from "src/components/VerifySearchForm";
import {
  VerificationError,
  pageNumberFromQueryParams,
  searchFromQueryParams,
  searchHolders,
  searchToQueryString,
} from "src/lib/verification";

type SearchResults = Awaited<ReturnType<typeof searchHolders>>;

/**
 * How one search ended: its results, or why it failed. `query` is the query string of the page
 * address the search ran for. `problem` is `limited` when the rate limit was reached and `load`
 * for any other failure.
 */
type SearchOutcome = { query: string } & (
  { results: SearchResults } | { problem: "limited" | "load" }
);

/**
 * The search form and, under it, its results. The search terms are kept in the
 * page's address, so the results are still shown after a reload, or after going
 * back from a PA's page.
 */
function Verify() {
  const { t } = useTranslation("verify");
  const router = useRouter();
  const params = useSearchParams();
  const query = params.toString();
  const [outcome, setOutcome] = useState<SearchOutcome | null>(null);
  // The query string whose results are hidden because the visitor switched to the other kind of search.
  const [clearedQuery, setClearedQuery] = useState<string | null>(null);

  useEffect(() => {
    const queryParams = new URLSearchParams(query);
    const search = searchFromQueryParams(queryParams);
    if (!search) return undefined;
    let isLatestRequest = true;
    searchHolders(search, pageNumberFromQueryParams(queryParams))
      .then((results) => {
        if (isLatestRequest) setOutcome({ query, results });
      })
      .catch((error: unknown) => {
        const rateLimited =
          error instanceof VerificationError && error.status === 429;
        if (isLatestRequest)
          setOutcome({ query, problem: rateLimited ? "limited" : "load" });
      });
    return () => {
      isLatestRequest = false;
    };
  }, [query]);

  const search = searchFromQueryParams(params);
  // Show an outcome only if it is for the search now in the page address.
  const shownOutcome =
    outcome?.query === query && clearedQuery !== query ? outcome : null;

  return (
    <div className="usa-section">
      <div className="grid-container">
        <div className="grid-row">
          <div className="grid-col-12 desktop:grid-col-8">
            {shownOutcome &&
              "problem" in shownOutcome &&
              shownOutcome.problem === "limited" && (
                <AlertBanner
                  type="warning"
                  heading={t("errors.limitedHeading")}
                >
                  {t("errors.limited")}
                </AlertBanner>
              )}
            {shownOutcome &&
              "problem" in shownOutcome &&
              shownOutcome.problem === "load" && (
                <AlertBanner type="error" heading={t("errors.heading")}>
                  {t("errors.load")}
                </AlertBanner>
              )}
            <PageHeading title={t("title")} intro={t("intro")} />
            <div className="bg-base-lightest padding-3 border border-base-lighter radius-md">
              <VerifySearchForm
                key={query}
                search={search}
                onSearch={(next) => {
                  setClearedQuery(null);
                  router.push(`/verify?${searchToQueryString(next)}`);
                }}
                onSwitch={() => setClearedQuery(query)}
              />
            </div>
            {search && shownOutcome && "results" in shownOutcome && (
              <VerifyResults
                search={search}
                holders={shownOutcome.results.data}
                page={shownOutcome.results.page}
                onPage={(page) =>
                  router.push(`/verify?${searchToQueryString(search, page)}`)
                }
              />
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

/** The public lookup: anyone can search for a PA and see their compact privileges, without an account. */
export default function Page() {
  // The client is built as static pages, and Next.js then requires <Suspense> around a component that reads the query string.
  return (
    <Suspense>
      <Verify />
    </Suspense>
  );
}
