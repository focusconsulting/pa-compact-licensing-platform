import { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import CaseNotices from "src/app/applications/case/CaseNotices";
import {
  Attestations,
  EligibilityRequirementsToCheck,
  InformationRequested,
  PersonalInformation,
} from "src/app/applications/case/CaseSections";
import LicenseDetails from "src/app/applications/case/LicenseDetails";
import type { CaseOutcome } from "src/app/applications/case/useApplicationCase";
import AlertBanner from "src/components/AlertBanner";
import CaseLayout from "src/components/CaseLayout";
import StatusTag from "src/components/StatusTag";
import type { ApplicationCase } from "src/lib/applicationReview";
import { formatDate } from "src/lib/dates";

export interface CaseViewProps {
  outcome: CaseOutcome | null;
  /** Draws what follows the application's notices, above its sections, once the application has loaded. */
  renderUnderNotices?: (
    application: ApplicationCase,
    stateCode: string,
    stateName: string,
  ) => ReactNode;
  /** Draws what follows the application's sections, such as a form, once the application has loaded. */
  children?: (
    application: ApplicationCase,
    stateCode: string,
    stateName: string,
  ) => ReactNode;
}

/** One application as its reviewer reads it: its notices, then each section, then `children`. When there is no application to show, it says why. */
export default function CaseView({
  outcome,
  renderUnderNotices,
  children,
}: CaseViewProps) {
  const { t } = useTranslation("review");
  if (outcome?.kind !== "loaded") {
    return (
      <div className="usa-section">
        <div className="grid-container">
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
  const { item: application, stateCode, stateName, states } = outcome;
  return (
    <div className="usa-section">
      <div className="grid-container">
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
          banner={
            <>
              <CaseNotices application={application} stateName={stateName} />
              {renderUnderNotices?.(application, stateCode, stateName)}
            </>
          }
        >
          <InformationRequested
            application={application}
            stateCode={stateCode}
          />
          <LicenseDetails license={application.license} stateName={stateName} />
          <EligibilityRequirementsToCheck
            application={application}
            stateName={stateName}
          />
          <PersonalInformation
            personal={application.personal}
            states={states}
          />
          <Attestations
            statements={application.statements}
            swornName={application.sworn_name}
            swornAt={application.sworn_at}
          />
          {children?.(application, stateCode, stateName)}
        </CaseLayout>
      </div>
    </div>
  );
}
