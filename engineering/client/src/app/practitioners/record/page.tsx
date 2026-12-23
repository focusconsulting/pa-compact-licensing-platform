"use client";

import { Button } from "@trussworks/react-uswds";
import { Suspense, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  Attestations,
  PersonalInformation,
  Requirements,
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
import { useRecordFromAddress } from "src/lib/useRecordFromAddress";

/** A PA's record and the name of the state that decided its latest application. */
interface RecordWithStates {
  record: PractitionerRecord;
  /** Empty when the PA has sent no application. */
  decidingStateName: string;
}

/** Loads the record, and the name of the state that decided its application, which may not be the reader's own state. */
async function loadRecordWithStates(
  stateCode: string,
  practitionerId: string,
): Promise<RecordWithStates> {
  const [record, states] = await Promise.all([
    loadPractitionerRecord(stateCode, practitionerId),
    loadStates(),
  ]);
  const decidingState = record.application?.state_code;
  return {
    record,
    decidingStateName: decidingState ? nameOfState(states, decidingState) : "",
  };
}

/** The files the deciding state attached to its decision. Each opens in a new tab. */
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

  const open = (documentId: string, fileName: string) => {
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
              onClick={() => open(document.id, document.file_name)}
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
function History({ events }: { events: RecordEvent[] }) {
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
            cell: (event) => formatDate(event.at),
          },
          {
            key: "what",
            header: t("record.history.what"),
            cell: (event) => t(`record.history.kind.${event.what}`),
          },
          {
            key: "by",
            header: t("record.history.by"),
            cell: (event) => event.by,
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
      <Requirements
        stateName={decidingStateName}
        intro={t("record.eligibility.withdrawn")}
      />
    );
  }
  if (!application.decided_at) return null;
  const decided = {
    state: decidingStateName,
    date: formatDate(application.decided_at),
  };
  return (
    <Requirements
      stateName={decidingStateName}
      intro={
        application.status === "denied"
          ? t("record.eligibility.reviewed", decided)
          : t("record.eligibility.checked", decided)
      }
    />
  );
}

/** One PA's record: the summary, then each section in the order staff read them. */
function Record({
  record,
  decidingStateName,
  stateCode,
  states,
}: RecordWithStates & { stateCode: string; states: State[] }) {
  const { t } = useTranslation("review");
  const { application } = record;
  return (
    <CaseLayout
      breadcrumbs={[
        { label: t("case.breadcrumbs.home"), href: "/dashboard" },
        // The list of PA records is not built yet, so this is not a link.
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
      {record.history.length > 0 && <History events={record.history} />}
    </CaseLayout>
  );
}

/** Loads the record of the PA named in the address for the signed-in user's state. */
function PractitionerRecordPage() {
  const { t } = useTranslation("review");
  const outcome = useRecordFromAddress(loadRecordWithStates);
  return (
    <div className="usa-section">
      <div className="grid-container">
        {outcome?.kind === "loaded" && (
          <Record
            record={outcome.record.record}
            decidingStateName={outcome.record.decidingStateName}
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
