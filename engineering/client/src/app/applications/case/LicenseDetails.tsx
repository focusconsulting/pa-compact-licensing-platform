import { useTranslation } from "react-i18next";

import { CaseSection } from "src/components/CaseLayout";
import DataTable, { type Column } from "src/components/DataTable";
import LicenseComparisonTable from "src/components/LicenseComparisonTable";
import {
  type FsmbLookup,
  type LicenseComparison,
  fsmbReportLacksClaimedNumber,
} from "src/lib/applicationReview";
import { formatDate } from "src/lib/dates";

type FsmbLicense = FsmbLookup["licenses"][number];

/** What FSMB reported: its licenses from this state, or why there are none to show. */
function FsmbLicenses({
  fsmb,
  stateName,
}: {
  fsmb: FsmbLookup;
  stateName: string;
}) {
  const { t } = useTranslation("review");
  const yesOrNoLabel = (matches: boolean) =>
    matches ? t("case.license.yes") : t("case.license.no");
  const columns: Column<FsmbLicense>[] = [
    {
      key: "number",
      header: t("case.fsmb.number"),
      cell: (license) => license.license_number ?? t("case.fsmb.notGiven"),
    },
    {
      key: "expires",
      header: t("case.fsmb.expires"),
      cell: (license) =>
        license.expires_on
          ? formatDate(license.expires_on)
          : t("case.fsmb.notGiven"),
    },
    {
      key: "status",
      header: t("case.fsmb.status"),
      cell: (license) => license.status ?? t("case.fsmb.notGiven"),
    },
    {
      key: "numberMatches",
      header: t("case.fsmb.numberMatches"),
      cell: (license) => yesOrNoLabel(license.number_matches),
    },
    {
      key: "expiryMatches",
      header: t("case.fsmb.expiryMatches"),
      cell: (license) => yesOrNoLabel(license.expiry_matches),
    },
  ];
  if (fsmb.outcome !== "found") {
    return <p>{t(`case.fsmb.${fsmb.outcome}`)}</p>;
  }
  if (fsmb.licenses.length === 0) {
    return <p>{t("case.fsmb.none", { state: stateName })}</p>;
  }
  return (
    <>
      <h3>{t("case.fsmb.heading", { state: stateName })}</h3>
      {fsmb.as_of && (
        <p className="text-base">
          {t("case.fsmb.asOf", { date: formatDate(fsmb.as_of) })}
        </p>
      )}
      <DataTable
        columns={columns}
        rows={fsmb.licenses}
        rowKey={(license) =>
          `${license.license_number}-${license.expires_on}-${license.reported_on}`
        }
        caption={t("case.fsmb.caption", { state: stateName })}
      />
    </>
  );
}

/** The license the PA gave beside the state's record of it, and FSMB's when the state's record is missing or differs, or FSMB lists no license under that number. */
export default function LicenseDetails({
  license,
  stateName,
}: {
  license: LicenseComparison;
  stateName: string;
}) {
  const { t } = useTranslation("review");
  const { t: tStatus } = useTranslation("status");
  const licenseOnRecord = license.on_record;
  const notFound = t("case.license.notFound");
  const notProvided = t("case.license.notProvided");
  const showFsmb =
    license.fsmb !== null &&
    (licenseOnRecord === null ||
      !license.expiry_matches ||
      fsmbReportLacksClaimedNumber(license));
  return (
    <CaseSection heading={t("case.license.heading")}>
      {licenseOnRecord && (
        <p className="text-base">
          {t("case.license.asOf", {
            state: stateName,
            date: formatDate(licenseOnRecord.as_of),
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
            onRecord: licenseOnRecord
              ? licenseOnRecord.license_number
              : notFound,
            matches: license.number_matches,
          },
          {
            label: t("case.license.expires"),
            provided: license.claimed_expires_on
              ? formatDate(license.claimed_expires_on)
              : notProvided,
            onRecord: licenseOnRecord?.expires_on
              ? formatDate(licenseOnRecord.expires_on)
              : notFound,
            matches: license.expiry_matches,
          },
        ]}
      />
      {license.number_matches && (
        <p>{t("case.license.checkWhose", { state: stateName })}</p>
      )}
      {licenseOnRecord && (
        <p>
          {t("case.license.statusLine", {
            status: tStatus(`license.${licenseOnRecord.status}`),
            restriction: licenseOnRecord.is_unrestricted
              ? t("case.license.unrestricted")
              : t("case.license.restricted"),
          })}{" "}
          {licenseOnRecord.issued_on &&
            t("case.license.issued", {
              date: formatDate(licenseOnRecord.issued_on),
            })}{" "}
          {t(`case.license.source.${licenseOnRecord.source}`, {
            state: stateName,
          })}
        </p>
      )}
      {showFsmb && license.fsmb && (
        <FsmbLicenses fsmb={license.fsmb} stateName={stateName} />
      )}
    </CaseSection>
  );
}
