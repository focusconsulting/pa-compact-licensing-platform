import { useTranslation } from "react-i18next";

import AlertBanner from "src/components/AlertBanner";
import type { RecordWithStates } from "src/lib/practitionerRecord";
import type { ItemFromAddressOutcome } from "src/lib/useItemFromAddress";

/** What a page about one PA's record shows when it has none: why there is none, or nothing while the record loads. */
export default function NoRecordToShow({
  outcome,
}: {
  outcome: Exclude<
    ItemFromAddressOutcome<RecordWithStates>,
    { kind: "loaded" }
  > | null;
}) {
  const { t } = useTranslation("review");
  return (
    <div className="usa-section">
      <div className="grid-container">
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
