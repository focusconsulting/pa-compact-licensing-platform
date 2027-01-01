import {
  SummaryBox,
  SummaryBoxContent,
  SummaryBoxHeading,
} from "@trussworks/react-uswds";
import { useTranslation } from "react-i18next";

import type { RecordApplication } from "src/lib/practitionerRecord";
import { formatDate } from "src/lib/dates";

/** Returns the lines under the heading of the summary of the application of the PA called `name`: what the decision rests on, why the application was withdrawn or the eligibility rescinded, or where an undecided application stands. Each is left out when the record lacks what it says. */
function useSummaryLines(
  name: string,
  application: RecordApplication,
  decidingStateName: string,
): string[] {
  const { t } = useTranslation("review");
  // Null while the application is undecided. Only the state that decided is given the name
  // of who decided, so any other state is shown the deciding state's name.
  const decidedByAndDate = application.decided_at
    ? {
        by: application.decided_by ?? decidingStateName,
        date: formatDate(application.decided_at),
      }
    : null;
  if (application.status === "eligible") {
    return [
      t("record.summary.stateOfLicense", { state: decidingStateName, name }),
      application.license_number &&
        application.license_expires_on &&
        t("record.summary.license", {
          number: application.license_number,
          date: formatDate(application.license_expires_on),
        }),
      decidedByAndDate && t("record.summary.verified", decidedByAndDate),
      application.background_check_completed_on &&
        t("record.summary.backgroundCheck", {
          date: formatDate(application.background_check_completed_on),
        }),
    ].filter((line) => typeof line === "string");
  }
  if (application.status === "denied") {
    return [
      decidedByAndDate && t("record.summary.decided", decidedByAndDate),
      application.denial_reason &&
        t("record.summary.reason", { reason: application.denial_reason }),
      t("record.summary.appeal", { name, state: decidingStateName }),
    ].filter((line) => typeof line === "string");
  }
  if (application.status === "withdrawn") {
    // The API gives the day of withdrawal on every withdrawn application.
    const date = formatDate(String(application.withdrawn_at));
    const applyAgain = t("record.summary.applyAgain", { name });
    if (!application.withdrawn_by_state) {
      return [t("record.summary.withdrawnByPa", { name, date }), applyAgain];
    }
    return [
      t("record.summary.withdrawnByState", {
        name,
        state: decidingStateName,
        date,
      }),
      t("record.summary.incomplete", { name, state: decidingStateName }),
      applyAgain,
    ];
  }
  if (application.status === "eligibility_withdrawn") {
    return [
      t("record.summary.rescinded", {
        name,
        state: decidingStateName,
        // The API gives the day of rescission whenever eligibility was rescinded.
        date: formatDate(String(application.eligibility_withdrawn_at)),
      }),
      // The API gives the reason only to staff of the state that wrote it.
      application.eligibility_withdrawal_reason &&
        t("record.summary.rescissionReason", {
          reason: application.eligibility_withdrawal_reason,
        }),
      t("record.summary.appeal", { name, state: decidingStateName }),
    ].filter((line) => typeof line === "string");
  }
  return [
    t("record.summary.applied", {
      state: decidingStateName,
      date: formatDate(application.opened_at),
    }),
  ];
}

/** The box at the top of a PA's record: where their latest application stands, and what the decision on it rests on. */
export default function RecordSummary({
  name,
  application,
  decidingStateName,
}: {
  name: string;
  application: RecordApplication;
  decidingStateName: string;
}) {
  const { t } = useTranslation("review");
  const lines = useSummaryLines(name, application, decidingStateName);
  return (
    <SummaryBox>
      <SummaryBoxHeading headingLevel="h2">
        {t(`record.summary.heading.${application.status}`)}
      </SummaryBoxHeading>
      <SummaryBoxContent>
        {lines.map((line) => (
          <p key={line} className="margin-y-0">
            {line}
          </p>
        ))}
      </SummaryBoxContent>
    </SummaryBox>
  );
}
