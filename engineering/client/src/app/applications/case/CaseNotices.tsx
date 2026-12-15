import Link from "next/link";
import { useTranslation } from "react-i18next";

import AlertBanner from "src/components/AlertBanner";
import {
  type ApplicationCase,
  fsmbReportLacksClaimedNumber,
  recordHref,
  requestHref,
} from "src/lib/applicationReview";
import { formatDate } from "src/lib/dates";

/** The link to the page where staff ask the PA for more, shown only to staff who may ask now. */
function AskForMore({ application }: { application: ApplicationCase }) {
  const { t } = useTranslation("review");
  if (!application.may_review) return null;
  return (
    // A span, not a paragraph: the alert already puts its text in one, and a paragraph cannot hold another.
    <span className="display-block">
      <Link className="usa-link" href={requestHref(application.id)}>
        {t("case.askForMore", { name: application.name })}
      </Link>
    </span>
  );
}

/** What staff should know before reading the application: a license the state has no record of or holds as another PA's, a date that differs, a license FSMB does not list for the PA, or an earlier decision of not eligible. */
export default function CaseNotices({
  application,
  stateName,
}: {
  application: ApplicationCase;
  stateName: string;
}) {
  const { t } = useTranslation("review");
  const { license, earlier_denial: earlier, name } = application;
  const number = license.claimed_number;
  return (
    <>
      {!license.on_record && (
        <AlertBanner
          type="warning"
          heading={t("case.notOnRecord.heading", { state: stateName })}
        >
          {number
            ? t("case.notOnRecord.text", { number, state: stateName, name })
            : t("case.notOnRecord.noNumber", { name })}
          <AskForMore application={application} />
        </AlertBanner>
      )}
      {license.on_record_belongs_to_another_pa && (
        <AlertBanner type="warning" heading={t("case.anotherPa.heading")}>
          {t("case.anotherPa.text", { number, state: stateName, name })}
          <AskForMore application={application} />
        </AlertBanner>
      )}
      {license.on_record &&
        !license.on_record_belongs_to_another_pa &&
        !license.expiry_matches && (
          <AlertBanner type="warning" heading={t("case.expiryDiffers.heading")}>
            {t("case.expiryDiffers.text")}
            <AskForMore application={application} />
          </AlertBanner>
        )}
      {license.number_matches && fsmbReportLacksClaimedNumber(license) && (
        <AlertBanner type="warning" heading={t("case.notWithFsmb.heading")}>
          {t("case.notWithFsmb.text", { number, state: stateName, name })}
          <AskForMore application={application} />
        </AlertBanner>
      )}
      {earlier && (
        <AlertBanner type="info">
          {t("case.earlierDenial.text", {
            name,
            state: stateName,
            applied: formatDate(earlier.opened_at),
            decided: formatDate(earlier.decided_at),
          })}
          <span className="display-block">
            <Link
              className="usa-link"
              href={recordHref(earlier.practitioner_id)}
            >
              {t("case.earlierDenial.link", { name })}
            </Link>
          </span>
        </AlertBanner>
      )}
    </>
  );
}
