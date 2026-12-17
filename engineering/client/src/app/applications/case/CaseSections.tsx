import Link from "next/link";
import { ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";

import AlertBanner from "src/components/AlertBanner";
import { CaseSection } from "src/components/CaseLayout";
import DataTable from "src/components/DataTable";
import InformationRequestThread, {
  type ThreadFile,
} from "src/components/InformationRequestThread";
import {
  type ApplicationCase,
  type CertificationLookup,
  type InformationRequest,
  downloadDocument,
  withdrawHref,
} from "src/lib/applicationReview";
import { formatDate } from "src/lib/dates";

const BYTES_PER_KILOBYTE = 1024;

/** A file's type as its name shows it, such as "PDF" for "transcript.pdf". */
const fileType = (fileName: string) =>
  fileName.slice(fileName.lastIndexOf(".") + 1).toUpperCase();

/** What to do about the request the PA did not answer in time: why the application is incomplete, and a link to withdraw it for staff who may. */
function WithdrawIncomplete({ application }: { application: ApplicationCase }) {
  const { t } = useTranslation("review");
  return (
    <>
      <p className="margin-top-0">
        {t("case.thread.incomplete", {
          name: application.name,
          // The API gives the day to answer by on every application that waits on its PA.
          date: formatDate(String(application.resubmit_by)),
        })}{" "}
        {application.may_withdraw && t("case.thread.withdrawToClose")}
      </p>
      {application.may_withdraw && (
        <Link className="usa-button" href={withdrawHref(application.id)}>
          {t("case.thread.withdraw")}
        </Link>
      )}
    </>
  );
}

/** Returns the line saying who asked and when. A request the system recorded names no one, so the state is named instead. */
function useAskedLine(stateName: string) {
  const { t } = useTranslation("review");
  return (request: InformationRequest) => {
    const date = formatDate(request.requested_at);
    return request.asked_by_caller
      ? t("case.thread.asked", { date })
      : t("case.thread.askedBy", { by: request.asked_by ?? stateName, date });
  };
}

/** Returns the line saying when the PA replied, or that they have not. */
function useRepliedLine(application: ApplicationCase) {
  const { t } = useTranslation("review");
  const { name } = application;
  const canStillReplyInTime =
    application.status === "info_requested" && !application.is_incomplete;
  return (request: InformationRequest) => {
    if (request.replied_at) {
      return t("case.thread.replied", {
        name,
        date: formatDate(request.replied_at),
      });
    }
    return canStillReplyInTime
      ? t("case.thread.waiting", { name })
      : t("case.thread.unanswered", { name });
  };
}

/** Each request the state made on the application, newest first, with the PA's reply. A file opens in a new tab. */
export function InformationRequested({
  application,
  stateCode,
  stateName,
}: {
  application: ApplicationCase;
  stateCode: string;
  stateName: string;
}) {
  const { t } = useTranslation("review");
  const [failedFile, setFailedFile] = useState<string | null>(null);
  const askedLine = useAskedLine(stateName);
  const repliedLine = useRepliedLine(application);
  const { information_requests: requests } = application;
  if (requests.length === 0) return null;

  const openFile = (file: ThreadFile) => {
    setFailedFile(null);
    downloadDocument(stateCode, file.id).catch(() => setFailedFile(file.label));
  };

  return (
    <CaseSection heading={t("case.thread.heading")}>
      {failedFile && (
        <AlertBanner type="error" slim>
          {t("case.thread.downloadFailed", { fileName: failedFile })}
        </AlertBanner>
      )}
      <InformationRequestThread
        onOpenFile={openFile}
        entries={requests.map((request) => ({
          key: request.requested_at,
          askedLine: askedLine(request),
          note: request.note,
          repliedLine: repliedLine(request),
          reply: request.reply,
          files: request.documents.map((document) => ({
            id: document.id,
            label: t("case.thread.file", {
              fileName: document.file_name,
              type: fileType(document.file_name),
              size: Math.ceil(document.size_bytes / BYTES_PER_KILOBYTE),
            }),
          })),
          nextStep: application.is_incomplete && !request.replied_at && (
            <WithdrawIncomplete application={application} />
          ),
        }))}
      />
    </CaseSection>
  );
}

/** What NCCPA last answered about the PA's certification number, under the requirement it bears on. */
function Certification({ lookup }: { lookup: CertificationLookup }) {
  const { t } = useTranslation("review");
  if (lookup.outcome !== "found") {
    // NCCPA is only ever asked for one PA by number, so the other outcomes are these two.
    const outcome = lookup.outcome === "failed" ? "failed" : "no_match";
    return (
      <div className="text-base-dark">{t(`case.certification.${outcome}`)}</div>
    );
  }
  return (
    <div className="text-base-dark">
      {t("case.certification.found", { status: lookup.status })}{" "}
      {lookup.certified_on &&
        lookup.expires_on &&
        t("case.certification.dates", {
          certified: formatDate(lookup.certified_on),
          expires: formatDate(lookup.expires_on),
        })}{" "}
      {t("case.certification.checked", { date: formatDate(lookup.fetched_at) })}
      {lookup.last_name_differs && (
        <strong className="display-block">
          {t("case.certification.lastNameDiffers")}
        </strong>
      )}
    </div>
  );
}

/** The seven requirements for eligibility under a line saying where the state is with them. `underCertification` is shown under the one about NCCPA certification. */
export function Requirements({
  intro,
  stateName,
  underCertification,
}: {
  intro: string;
  stateName: string;
  underCertification?: ReactNode;
}) {
  const { t } = useTranslation("review");
  return (
    <CaseSection heading={t("case.eligibility.heading")}>
      <p>{intro}</p>
      <ul className="usa-list">
        <li>{t("case.eligibility.program")}</li>
        <li>
          {t("case.eligibility.nccpa")}
          {underCertification}
        </li>
        <li>{t("case.eligibility.conviction")}</li>
        <li>{t("case.eligibility.controlledSubstance")}</li>
        <li>{t("case.eligibility.ssn")}</li>
        <li>{t("case.eligibility.license", { state: stateName })}</li>
        <li>{t("case.eligibility.adverseAction")}</li>
      </ul>
    </CaseSection>
  );
}

/** The requirements staff check before deciding, with NCCPA's answer under the one about certification. */
export function Eligibility({
  application,
  stateName,
}: {
  application: ApplicationCase;
  stateName: string;
}) {
  const { t } = useTranslation("review");
  return (
    <Requirements
      intro={t("case.eligibility.intro")}
      stateName={stateName}
      underCertification={
        application.certification && (
          <Certification lookup={application.certification} />
        )
      }
    />
  );
}

interface PersonalItem {
  label: string;
  details: string;
}

/** What the PA entered about themselves, one row for each item. */
export function PersonalInformation({
  personal,
}: {
  personal: ApplicationCase["personal"];
}) {
  const { t } = useTranslation("review");
  const none = t("case.personal.none");
  const joined = (parts: (string | number | null)[]) =>
    parts.filter(Boolean).join(", ") || none;
  const items: PersonalItem[] = [
    { label: t("case.personal.legalName"), details: personal.legal_name },
    {
      label: t("case.personal.dateOfBirth"),
      details: personal.date_of_birth
        ? formatDate(personal.date_of_birth)
        : none,
    },
    {
      label: t("case.personal.email"),
      details: personal.correspondence_email ?? none,
    },
    {
      label: t("case.personal.residence"),
      details: joined([
        personal.residence_line1,
        personal.residence_line2,
        personal.residence_city,
        personal.residence_region,
        personal.residence_postal_code,
      ]),
    },
    {
      label: t("case.personal.otherNames"),
      details: joined(personal.other_names),
    },
    {
      label: t("case.personal.nccpaNumber"),
      details: personal.nccpa_certification_number ?? none,
    },
    {
      label: t("case.personal.program"),
      details: joined([
        personal.pa_program_name,
        personal.pa_program_graduation_year,
      ]),
    },
  ];
  return (
    <CaseSection heading={t("case.personal.heading")}>
      <DataTable
        caption={t("case.personal.caption")}
        rows={items}
        rowKey={(item) => item.label}
        columns={[
          {
            key: "item",
            header: t("case.personal.item"),
            cell: (item) => item.label,
          },
          {
            key: "details",
            header: t("case.personal.details"),
            cell: (item) => item.details,
          },
        ]}
      />
    </CaseSection>
  );
}

/** The statements the PA agreed to, in their words, and the name they typed to swear to the application. */
export function Attestations({
  statements,
  swornName,
  swornAt,
}: {
  statements: ApplicationCase["statements"];
  swornName: string | null;
  swornAt: string | null;
}) {
  const { t } = useTranslation("review");
  const heading = swornAt
    ? t("case.attestations.heading", { date: formatDate(swornAt) })
    : t("case.attestations.headingUndated");
  return (
    <CaseSection heading={heading}>
      <ul className="usa-list">
        {statements.map((statement) => (
          <li key={statement.code}>“{statement.text}”</li>
        ))}
      </ul>
      {swornAt && swornName && (
        <p>
          {t("case.attestations.signed", {
            name: swornName,
            date: formatDate(swornAt),
          })}
        </p>
      )}
    </CaseSection>
  );
}
