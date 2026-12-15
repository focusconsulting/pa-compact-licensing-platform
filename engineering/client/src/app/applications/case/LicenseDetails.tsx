import { useTranslation } from "react-i18next";

import { CaseSection } from "src/components/CaseLayout";
import LicenseComparisonTable from "src/components/LicenseComparisonTable";
import type { LicenseComparison } from "src/lib/applicationReview";
import { formatDate } from "src/lib/dates";

/** The license the PA gave beside the state's record of it. */
export default function LicenseDetails({
  license,
  stateName,
}: {
  license: LicenseComparison;
  stateName: string;
}) {
  const { t } = useTranslation("review");
  const { t: tStatus } = useTranslation("status");
  const record = license.on_record;
  const notFound = t("case.license.notFound");
  const notProvided = t("case.license.notProvided");
  return (
    <CaseSection heading={t("case.license.heading")}>
      {record && (
        <p className="text-base">
          {t("case.license.asOf", {
            state: stateName,
            date: formatDate(record.as_of),
          })}
        </p>
      )}
      <LicenseComparisonTable
        caption={t("case.license.caption", { state: stateName })}
        headers={{
          item: t("case.license.item"),
          provided: t("case.license.provided"),
          onRecord: t("case.license.record", { state: stateName }),
          match: t("case.license.match", { state: stateName }),
        }}
        matchLabels={{ yes: t("case.license.yes"), no: t("case.license.no") }}
        items={[
          {
            label: t("case.license.number"),
            provided: license.claimed_number ?? notProvided,
            onRecord: record ? record.license_number : notFound,
            matches: license.number_matches,
          },
          {
            label: t("case.license.expires"),
            provided: license.claimed_expires_on
              ? formatDate(license.claimed_expires_on)
              : notProvided,
            onRecord: record?.expires_on
              ? formatDate(record.expires_on)
              : notFound,
            matches: license.expiry_matches,
          },
        ]}
      />
      {license.number_matches && (
        <p>{t("case.license.checkWhose", { state: stateName })}</p>
      )}
      {record && (
        <p>
          {t("case.license.statusLine", {
            status: tStatus(`license.${record.status}`),
            restriction: record.is_unrestricted
              ? t("case.license.unrestricted")
              : t("case.license.restricted"),
          })}{" "}
          {record.issued_on &&
            t("case.license.issued", {
              date: formatDate(record.issued_on),
            })}{" "}
          {t(`case.license.source.${record.source}`, { state: stateName })}
        </p>
      )}
    </CaseSection>
  );
}
