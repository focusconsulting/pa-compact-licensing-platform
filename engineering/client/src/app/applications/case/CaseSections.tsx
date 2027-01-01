import Link from "next/link";
import { ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";

import AlertBanner from "src/components/AlertBanner";
import { CaseSection } from "src/components/CaseLayout";
import DataTable from "src/components/DataTable";
import InformationRequestThread, {
  type ThreadFile,
} from "src/components/InformationRequestThread";
import { type State, nameOfState } from "src/lib/application";
import {
  type ApplicationCase,
  type CertificationLookup,
  type GroupVerification,
  type InformationRequest,
  downloadDocument,
  withdrawHref,
} from "src/lib/applicationReview";
import { formatDate } from "src/lib/dates";
import { formatPhone } from "src/lib/profile";

const BYTES_PER_KILOBYTE = 1024;

/** Returns the type of the file called `fileName` as its name shows it, such as "PDF" for "transcript.pdf". */
const fileExtensionInCapitals = (fileName: string) =>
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

/** Each request the state made on the application, newest first, with the PA's reply. A file the reader chooses is saved to their computer. */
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

  const downloadFile = (file: ThreadFile) => {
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
        onOpenFile={downloadFile}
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
              type: fileExtensionInCapitals(document.file_name),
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
function NccpaCertificationResult({ lookup }: { lookup: CertificationLookup }) {
  const { t } = useTranslation("review");
  if (lookup.outcome !== "found") {
    // A lookup can also end with several matches, but not here: NCCPA is asked about one
    // certification number, so it either fails or finds no one.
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
export function EligibilityRequirementsList({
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
export function EligibilityRequirementsToCheck({
  application,
  stateName,
}: {
  application: ApplicationCase;
  stateName: string;
}) {
  const { t } = useTranslation("review");
  return (
    <EligibilityRequirementsList
      intro={t("case.eligibility.intro")}
      stateName={stateName}
      underCertification={
        application.certification && (
          <NccpaCertificationResult lookup={application.certification} />
        )
      }
    />
  );
}

/** The groups of the PA's details a state verifies, as the API names them in `verified`. */
type VerifiedGroup =
  "identity" | "residence" | "contact" | "education" | "certification";

/** The items the PA can change after a state verifies them, as the API names them in `changed_at`. */
type ChangeableDetail = "address" | "phone" | "email";

interface PersonalItem {
  label: string;
  details: string;
  /** The group the item belongs to. The NPI belongs to none, because no state verifies it. */
  group?: VerifiedGroup;
  /** Which of the details the PA can change this item is, for an item that is one. */
  changeableDetail?: ChangeableDetail;
}

/**
 * The line under an item in a verified group: who entered it, if not the system, and which state
 * verified it and when. When the item itself changed after that, the line says so, because the
 * state never saw what it holds now. Another item of the group changing leaves the line as it is.
 */
function VerificationStamp({
  verification,
  changedAt,
  states,
}: {
  verification: GroupVerification;
  changedAt: string | undefined;
  states: State[];
}) {
  const { t } = useTranslation("review");
  return (
    <span className="display-block usa-hint">
      {verification.entered_by &&
        `${t("case.personal.enteredBy", { name: verification.entered_by })} `}
      {changedAt
        ? t("case.personal.changedAfterVerification", {
            changed: formatDate(changedAt),
            state: nameOfState(states, verification.state_code),
            verified: formatDate(verification.verified_at),
          })
        : t("case.personal.verifiedBy", {
            state: nameOfState(states, verification.state_code),
            date: formatDate(verification.verified_at),
          })}
    </span>
  );
}

/** What the PA entered about themselves, one row for each item. */
export function PersonalInformation({
  personal,
  states,
}: {
  personal: ApplicationCase["personal"];
  states: State[];
}) {
  const { t } = useTranslation("review");
  const none = t("case.personal.none");
  /** Returns the `parts` that have a value, joined with commas, or "None" when none has. */
  const joinWithCommasOrNone = (parts: (string | number | null)[]) =>
    parts.filter(Boolean).join(", ") || none;
  /** Returns the date `value` as the page shows dates, or "None" when it is null. */
  const formatDateOrNone = (value: string | null) =>
    value ? formatDate(value) : none;
  const items: PersonalItem[] = [
    {
      label: t("case.personal.legalName"),
      details: personal.legal_name,
      group: "identity",
    },
    {
      label: t("case.personal.dateOfBirth"),
      details: formatDateOrNone(personal.date_of_birth),
      group: "identity",
    },
    {
      label: t("case.personal.otherNames"),
      details: joinWithCommasOrNone(personal.other_names),
      group: "identity",
    },
    {
      label: t("case.personal.residence"),
      details: joinWithCommasOrNone([
        personal.residence_line1,
        personal.residence_line2,
        personal.residence_city,
        personal.residence_region,
        personal.residence_postal_code,
      ]),
      group: "residence",
      changeableDetail: "address",
    },
    {
      label: t("case.personal.email"),
      details: personal.correspondence_email ?? none,
      group: "contact",
      changeableDetail: "email",
    },
    {
      label: t("case.personal.phone"),
      details: personal.phone ? formatPhone(personal.phone) : none,
      group: "contact",
      changeableDetail: "phone",
    },
    {
      label: t("case.personal.program"),
      details: joinWithCommasOrNone([
        personal.pa_program_name,
        personal.pa_program_graduation_year,
      ]),
      group: "education",
    },
    {
      label: t("case.personal.nccpaNumber"),
      details: personal.nccpa_certification_number ?? none,
      group: "certification",
    },
    {
      label: t("case.personal.nccpaStatus"),
      details: personal.nccpa_certification_status ?? none,
      group: "certification",
    },
    {
      label: t("case.personal.nccpaExpires"),
      details: formatDateOrNone(personal.nccpa_certification_expires_on),
      group: "certification",
    },
    { label: t("case.personal.npi"), details: personal.npi ?? none },
  ];
  const rows = items.map((item) => ({
    label: item.label,
    details: (
      <>
        {item.details}
        {item.group && personal.verified[item.group] && (
          <VerificationStamp
            verification={personal.verified[item.group]}
            changedAt={
              item.changeableDetail &&
              personal.verified[item.group].changed_at[item.changeableDetail]
            }
            states={states}
          />
        )}
      </>
    ),
  }));
  return (
    <CaseSection heading={t("case.personal.heading")}>
      <DataTable
        caption={t("case.personal.caption")}
        rows={rows}
        rowKey={(row) => row.label}
        columns={[
          {
            key: "item",
            header: t("case.personal.item"),
            cell: (row) => row.label,
          },
          {
            key: "details",
            header: t("case.personal.details"),
            cell: (row) => row.details,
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
          <li key={statement.code}>
            {t("case.attestations.quoted", { text: statement.text })}
          </li>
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
