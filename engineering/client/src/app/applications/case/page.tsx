"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import CaseNotices from "src/app/applications/case/CaseNotices";
import {
  Attestations,
  Eligibility,
  InformationRequested,
  PersonalInformation,
} from "src/app/applications/case/CaseSections";
import LicenseDetails from "src/app/applications/case/LicenseDetails";
import AlertBanner from "src/components/AlertBanner";
import CaseLayout from "src/components/CaseLayout";
import ProtectedRoute from "src/components/ProtectedRoute";
import StatusTag from "src/components/StatusTag";
import { useCurrentUser } from "src/contexts/CurrentUserContext";
import { ApiError } from "src/lib/apiError";
import { loadStates, nameOfState } from "src/lib/application";
import {
  type ApplicationCase,
  loadApplicationCase,
} from "src/lib/applicationReview";
import { formatDate } from "src/lib/dates";

/** What the page shows: the application with its state's name, or why there is none to show. */
type Outcome =
  | { kind: "loaded"; application: ApplicationCase; stateName: string }
  | { kind: "notFound" }
  | { kind: "failed" };

/** One application, read-only: its notices, then each section in the order staff read them. */
function Case({
  application,
  stateName,
  stateCode,
}: {
  application: ApplicationCase;
  stateName: string;
  stateCode: string;
}) {
  const { t } = useTranslation("review");
  return (
    <CaseLayout
      breadcrumbs={[
        { label: t("case.breadcrumbs.home"), href: "/dashboard" },
        { label: t("case.breadcrumbs.queue"), href: "/applications" },
      ]}
      title={application.name}
      subtitle={
        <>
          <StatusTag
            kind="application"
            status={application.status}
            view="staff"
          />{" "}
          {formatDate(application.opened_at)}
          <span className="display-block">{t("case.kind")}</span>
        </>
      }
      banner={<CaseNotices application={application} stateName={stateName} />}
    >
      <InformationRequested application={application} stateCode={stateCode} />
      <LicenseDetails license={application.license} stateName={stateName} />
      <Eligibility application={application} stateName={stateName} />
      <PersonalInformation application={application} />
      <Attestations application={application} />
    </CaseLayout>
  );
}

/** Loads the application named in the address for the signed-in user's state. The ID is a query parameter because the site is a static export. */
function ApplicationCasePage() {
  const { t } = useTranslation("review");
  const { user } = useCurrentUser();
  const applicationId = useSearchParams().get("id");
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const stateCode = user?.state_code;

  useEffect(() => {
    setOutcome(null);
    if (!stateCode || !applicationId) {
      if (user) setOutcome({ kind: "notFound" });
      return undefined;
    }
    // A load for an application the user has since left must not overwrite the newer one.
    let current = true;
    Promise.all([loadApplicationCase(stateCode, applicationId), loadStates()])
      .then(([application, states]) => {
        const stateName = nameOfState(states, stateCode);
        if (current) setOutcome({ kind: "loaded", application, stateName });
      })
      .catch((error: unknown) => {
        const notFound =
          error instanceof ApiError && error.code === "NOT_FOUND";
        if (current) setOutcome({ kind: notFound ? "notFound" : "failed" });
      });
    return () => {
      current = false;
    };
  }, [user, stateCode, applicationId]);

  return (
    <div className="usa-section">
      <div className="grid-container">
        {outcome?.kind === "loaded" && stateCode && (
          <Case
            application={outcome.application}
            stateName={outcome.stateName}
            stateCode={stateCode}
          />
        )}
        {outcome?.kind === "notFound" && (
          <AlertBanner type="info" slim>
            {t("case.notFound")}
          </AlertBanner>
        )}
        {outcome?.kind === "failed" && (
          <AlertBanner type="error" heading={t("errorHeading")}>
            {t("case.loadFailed")}
          </AlertBanner>
        )}
      </div>
    </div>
  );
}

/** The page where a state's staff read one application. */
export default function Page() {
  return (
    <ProtectedRoute>
      <Suspense>
        <ApplicationCasePage />
      </Suspense>
    </ProtectedRoute>
  );
}
