"use client";

import { Button } from "@trussworks/react-uswds";
import Link from "next/link";
import { Suspense, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  Attestations,
  PersonalInformation,
  EligibilityRequirementsList,
} from "src/app/applications/case/CaseSections";
import NoRecordToShow from "src/app/practitioners/record/NoRecordToShow";
import RecordSummary from "src/app/practitioners/record/RecordSummary";
import AlertBanner from "src/components/AlertBanner";
import CaseLayout, { CaseSection } from "src/components/CaseLayout";
import DataTable from "src/components/DataTable";
import ProtectedRoute from "src/components/ProtectedRoute";
import { nameOfState } from "src/lib/application";
import { downloadDocument } from "src/lib/applicationReview";
import { formatDate } from "src/lib/dates";
import {
  type RecordApplication,
  type RecordEvent,
  type RecordWithStates,
  loadRecordWithStates,
  rescindHref,
} from "src/lib/practitionerRecord";
import {
  type RescissionNotice,
  takeRescissionNotice,
} from "src/lib/rescissionNotice";
import { useItemFromAddress } from "src/lib/useItemFromAddress";

/** The files the deciding state attached to its decision. A file the reader chooses is saved to their computer. */
function StateDocuments({
  application,
  stateCode,
}: {
  application: RecordApplication;
  stateCode: string;
}) {
  const { t } = useTranslation("review");
  const [failedFile, setFailedFile] = useState<string | null>(null);
  if (application.documents.length === 0) return null;

  /** Saves the document to the reader's computer, and names the file on the page when that fails. */
  const downloadDecisionDocument = (documentId: string, fileName: string) => {
    setFailedFile(null);
    downloadDocument(stateCode, documentId).catch(() =>
      setFailedFile(fileName),
    );
  };

  return (
    <CaseSection heading={t("record.documents.heading")}>
      {failedFile && (
        <AlertBanner type="error" slim>
          {t("case.thread.downloadFailed", { fileName: failedFile })}
        </AlertBanner>
      )}
      <ul className="usa-list usa-list--unstyled">
        {application.documents.map((document) => (
          <li key={document.id}>
            <Button
              type="button"
              unstyled
              onClick={() =>
                downloadDecisionDocument(document.id, document.file_name)
              }
            >
              {document.file_name}
            </Button>
          </li>
        ))}
      </ul>
    </CaseSection>
  );
}

/** What happened to the PA's application, newest first. */
function ApplicationHistoryTable({ events }: { events: RecordEvent[] }) {
  const { t } = useTranslation("review");
  return (
    <CaseSection heading={t("record.history.heading")}>
      <DataTable
        caption={t("record.history.heading")}
        rows={events.map((event, index) => ({ ...event, index }))}
        rowKey={(event) => String(event.index)}
        columns={[
          {
            key: "date",
            header: t("record.history.date"),
            cell: (event) => formatDate(event.happened_at),
          },
          {
            key: "what",
            header: t("record.history.what"),
            cell: (event) => t(`record.history.kind.${event.kind}`),
          },
          {
            key: "by",
            header: t("record.history.by"),
            cell: (event) => event.done_by,
          },
        ]}
      />
    </CaseSection>
  );
}

/** The requirements, under a line saying when the state checked them, or that the application was withdrawn first. Not shown while the state has yet to decide. */
function ClosedRequirements({
  application,
  decidingStateName,
}: {
  application: RecordApplication;
  decidingStateName: string;
}) {
  const { t } = useTranslation("review");
  if (application.status === "withdrawn") {
    return (
      <EligibilityRequirementsList
        stateName={decidingStateName}
        intro={t("record.eligibility.withdrawn")}
      />
    );
  }
  if (!application.decided_at) return null;
  const decidingStateAndDate = {
    state: decidingStateName,
    date: formatDate(application.decided_at),
  };
  return (
    <EligibilityRequirementsList
      stateName={decidingStateName}
      intro={
        application.status === "denied" ||
        application.status === "eligibility_withdrawn"
          ? t("record.eligibility.reviewed", decidingStateAndDate)
          : t("record.eligibility.checked", decidingStateAndDate)
      }
    />
  );
}

/** Says that the reader just rescinded the PA's eligibility, who was emailed, and which privileges ended. */
function RescissionRecorded({
  notice,
  name,
  states,
}: {
  notice: RescissionNotice;
  name: string;
  states: RecordWithStates["states"];
}) {
  const { t } = useTranslation("review");
  const stateNames = notice.privilegeStateCodes.map((code) =>
    nameOfState(states, code),
  );
  return (
    <AlertBanner type="success" heading={t("record.rescinded.heading")}>
      {stateNames.length === 0
        ? t("record.rescinded.noPrivileges", { name })
        : t("record.rescinded.privileges", {
            name,
            count: stateNames.length,
            states: new Intl.ListFormat("en").format(stateNames),
          })}
    </AlertBanner>
  );
}

/** One PA's record: the summary, then each section in the order staff read them. */
function PractitionerRecordView({
  recordWithStates: { record, decidingStateName, states },
  stateCode,
  notice,
}: {
  recordWithStates: RecordWithStates;
  stateCode: string;
  notice: RescissionNotice | null;
}) {
  const { t } = useTranslation("review");
  const { application } = record;
  return (
    <CaseLayout
      breadcrumbs={[
        { label: t("case.breadcrumbs.home"), href: "/dashboard" },
        // No page lists PA records, so this breadcrumb is not a link.
        { label: t("record.breadcrumb") },
      ]}
      notice={
        notice?.practitionerId === record.id && (
          <RescissionRecorded
            notice={notice}
            name={record.name}
            states={states}
          />
        )
      }
      title={record.name}
      banner={
        application ? (
          <>
            <RecordSummary
              name={record.name}
              application={application}
              decidingStateName={decidingStateName}
            />
            {application.may_withdraw_eligibility && (
              <p>
                <Link
                  className="usa-button usa-button--outline"
                  href={rescindHref(record.id)}
                >
                  {t("record.rescind")}
                </Link>
              </p>
            )}
          </>
        ) : (
          <AlertBanner type="info" slim>
            {t("record.noApplication", { name: record.name })}
          </AlertBanner>
        )
      }
    >
      {application && (
        <ClosedRequirements
          application={application}
          decidingStateName={decidingStateName}
        />
      )}
      <PersonalInformation personal={record.personal} states={states} />
      {application && (
        <>
          <Attestations
            statements={application.statements}
            swornName={application.sworn_name}
            swornAt={application.sworn_at}
          />
          <StateDocuments application={application} stateCode={stateCode} />
        </>
      )}
      <CaseSection heading={t("record.privileges.heading")}>
        <p>
          {application?.status === "eligible"
            ? t("record.privileges.noneYet")
            : t("record.privileges.none")}
        </p>
      </CaseSection>
      {record.history.length > 0 && (
        <ApplicationHistoryTable events={record.history} />
      )}
    </CaseLayout>
  );
}

/** Loads the record of the PA named in the address for the signed-in user's state. */
function PractitionerRecordPage() {
  const outcome = useItemFromAddress(loadRecordWithStates);
  const [notice, setNotice] = useState<RescissionNotice | null>(null);

  useEffect(() => {
    // React runs an effect twice in development. The second run finds nothing, and must not
    // clear what the first one took.
    const leftNotice = takeRescissionNotice();
    if (leftNotice) setNotice(leftNotice);
  }, []);

  if (outcome?.kind !== "loaded") return <NoRecordToShow outcome={outcome} />;
  return (
    <div className="usa-section">
      <div className="grid-container">
        <PractitionerRecordView
          recordWithStates={outcome.item}
          stateCode={outcome.stateCode}
          notice={notice}
        />
      </div>
    </div>
  );
}

/** The page where a state's staff read one PA's record. */
export default function Page() {
  return (
    <ProtectedRoute>
      <Suspense>
        <PractitionerRecordPage />
      </Suspense>
    </ProtectedRoute>
  );
}
