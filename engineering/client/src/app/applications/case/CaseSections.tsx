import { useTranslation } from "react-i18next";

import { CaseSection } from "src/components/CaseLayout";
import DataTable from "src/components/DataTable";
import type { ApplicationCase } from "src/lib/applicationReview";
import { formatDate } from "src/lib/dates";

/** The requirements staff check before deciding. */
export function Eligibility({ stateName }: { stateName: string }) {
  const { t } = useTranslation("review");
  return (
    <CaseSection heading={t("case.eligibility.heading")}>
      <p>{t("case.eligibility.intro")}</p>
      <ul className="usa-list">
        <li>{t("case.eligibility.program")}</li>
        <li>{t("case.eligibility.nccpa")}</li>
        <li>{t("case.eligibility.conviction")}</li>
        <li>{t("case.eligibility.controlledSubstance")}</li>
        <li>{t("case.eligibility.ssn")}</li>
        <li>{t("case.eligibility.license", { state: stateName })}</li>
        <li>{t("case.eligibility.adverseAction")}</li>
      </ul>
    </CaseSection>
  );
}

interface PersonalItem {
  label: string;
  details: string;
}

/** What the PA entered about themselves, one row for each item. */
export function PersonalInformation({
  application,
}: {
  application: ApplicationCase;
}) {
  const { t } = useTranslation("review");
  const { personal } = application;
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
