"use client";

import { CardGroup } from "@trussworks/react-uswds";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import AlertBanner from "src/components/AlertBanner";
import PageHeading from "src/components/PageHeading";
import PrivilegeCard from "src/components/PrivilegeCard";
import {
  VerificationError,
  fullName,
  loadHolder,
  pageNumberFromQueryParams,
  searchFromQueryParams,
  searchToQueryString,
  type Holder,
} from "src/lib/verification";

/** Why the PA is not shown: no such PA is listed, the rate limit was reached, or the load failed. */
type Problem = "missing" | "limited" | "load";

/** The HTTP statuses that mean no such PA is listed: 404 when the id is unknown, and 422 when it is not a valid id. */
const NOT_LISTED_STATUSES = new Set([404, 422]);

/** One PA's public record: their name, state of qualifying license, and a card per privilege. */
function Practitioner() {
  const { t } = useTranslation("verify");
  const params = useSearchParams();
  const id = params.get("id");
  const [loaded, setLoaded] = useState<{
    id: string;
    holder?: Holder;
    problem?: Problem;
  } | null>(null);

  useEffect(() => {
    if (!id) return undefined;
    let isLatestRequest = true;
    loadHolder(id)
      .then((holder) => {
        if (isLatestRequest) setLoaded({ id, holder });
      })
      .catch((error: unknown) => {
        const status = error instanceof VerificationError ? error.status : 0;
        let problem: Problem = "load";
        if (status === 429) problem = "limited";
        if (NOT_LISTED_STATUSES.has(status)) problem = "missing";
        if (isLatestRequest) setLoaded({ id, problem });
      });
    return () => {
      isLatestRequest = false;
    };
  }, [id]);

  const search = searchFromQueryParams(params);
  const backLink = search ? (
    <Link
      className="usa-link"
      href={`/verify?${searchToQueryString(search, pageNumberFromQueryParams(params))}`}
    >
      {t("holder.backToResults")}
    </Link>
  ) : (
    <Link className="usa-link" href="/verify">
      {t("holder.searchAgain")}
    </Link>
  );
  // Show what was loaded only if it is for the id now in the page address.
  const loadedForThisId = loaded?.id === id ? loaded : null;
  const problem = id ? loadedForThisId?.problem : "missing";
  const holder = loadedForThisId?.holder;

  return (
    <div className="usa-section">
      <div className="grid-container">
        <div className="grid-row">
          <div className="grid-col-12 desktop:grid-col-8">
            <p className="margin-top-0">{backLink}</p>
            {problem === "limited" && (
              <AlertBanner type="warning" heading={t("errors.limitedHeading")}>
                {t("errors.limited")}
              </AlertBanner>
            )}
            {problem === "load" && (
              <AlertBanner type="error" heading={t("errors.heading")}>
                {t("errors.load")}
              </AlertBanner>
            )}
            {problem === "missing" && (
              <>
                <PageHeading title={t("holder.missingTitle")} />
                <p>{t("holder.missing")}</p>
              </>
            )}
            {holder && (
              <>
                <PageHeading title={fullName(holder)} />
                <h2>{t("holder.license")}</h2>
                <p>{holder.state_of_qualifying_license.name}</p>
                <h2>{t("holder.privileges")}</h2>
                <CardGroup className="margin-top-2">
                  {holder.privileges.map((privilege) => (
                    <PrivilegeCard
                      key={privilege.number}
                      state={privilege.state.name}
                      number={privilege.number}
                      status={privilege.status}
                      activeFrom={privilege.issued_on}
                      expires={privilege.expires_on}
                      inactiveQualifier={false}
                    />
                  ))}
                </CardGroup>
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

/** One PA's page in the public lookup, reached from a search result. */
export default function Page() {
  // The client is built as static pages, and Next.js then requires <Suspense> around a component that reads the query string.
  return (
    <Suspense>
      <Practitioner />
    </Suspense>
  );
}
