"use client";

import { Button } from "@trussworks/react-uswds";
import { Suspense, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  Attestations,
  PersonalInformation,
  EligibilityRequirementsList,
} from "src/app/applications/case/CaseSections";
import RecordSummary from "src/app/practitioners/record/RecordSummary";
import AlertBanner from "src/components/AlertBanner";
import CaseLayout, { CaseSection } from "src/components/CaseLayout";
import DataTable from "src/components/DataTable";
import ProtectedRoute from "src/components/ProtectedRoute";
import { type State, loadStates, nameOfState } from "src/lib/application";
import { downloadDocument } from "src/lib/applicationReview";
import { formatDate } from "src/lib/dates";
import {
  type PractitionerRecord,
  type RecordApplication,
  type RecordEvent,
  loadPractitionerRecord,
} from "src/lib/practitionerRecord";
import { useItemFromAddress } from "src/lib/useItemFromAddress";

/** A PA's record and the name of the state that decided its latest application. */
interface RecordWithDecidingStateName {
  record: PractitionerRecord;
  /** Empty when the PA has sent no application. */
  decidingStateName: string;
}

/**
 * Loads the record of the PA with ID `practitionerId` as the state with code `stateCode` may see
 * it. Returns the record with the name of the state that decided the PA's application, which may
 * not be the reader's own state.
 */
async function loadRecordWithDecidingStateName(
  stateCode: string,
  practitionerId: string,
): Promise<RecordWithDecidingStateName> {
  const [record, states] = await Promise.all([
    loadPractitionerRecord(stateCode, practitionerId),
    loadStates(),
  ]);
  const decidingStateCode = record.application?.state_code;
  return {
    record,
    decidingStateName: decidingStateCode
      ? nameOfState(states, decidingStateCode)
      : "",
  };
}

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
        application.status === "denied"
          ? t("record.eligibility.reviewed", decidingStateAndDate)
          : t("record.eligibility.checked", decidingStateAndDate)
      }
    />
  );
}

/** One PA's record: the summary, then each section in the order staff read them. */
function PractitionerRecordView({
  record,
  decidingStateName,
  stateCode,
  states,
}: RecordWithDecidingStateName & { stateCode: string; states: State[] }) {
  const { t } = useTranslation("review");
  const { application } = record;
  return (
    <CaseLayout
      breadcrumbs={[
        { label: t("case.breadcrumbs.home"), href: "/dashboard" },
        // No page lists PA records, so this breadcrumb is not a link.
        { label: t("record.breadcrumb") },
      ]}
      title={record.name}
      banner={
        application ? (
          <RecordSummary
            name={record.name}
            application={application}
            decidingStateName={decidingStateName}
          />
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
  const { t } = useTranslation("review");
  const outcome = useItemFromAddress(loadRecordWithDecidingStateName);
  return (
    <div className="usa-section">
      <div className="grid-container">
        {outcome?.kind === "loaded" && (
          <PractitionerRecordView
            record={outcome.item.record}
            decidingStateName={outcome.item.decidingStateName}
            stateCode={outcome.stateCode}
            states={outcome.states}
          />
        )}
        {outcome?.kind === "notFound" && (
          <AlertBanner type="info" slim>
            {t("record.notFound")}
          </AlertBanner>
        )}
        {outcome?.kind === "failed" && (
          <AlertBanner type="error" heading={t("errorHeading")}>
            {t("record.loadFailed")}
          </AlertBanner>
        )}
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
