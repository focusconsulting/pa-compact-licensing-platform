import { useTranslation } from "react-i18next";

import type { CaseOutcome } from "src/app/applications/case/useApplicationCase";
import AlertBanner from "src/components/AlertBanner";

/** What a page about one application shows when it has none: why there is none, or nothing while the application loads. */
export default function NoCaseToShow({
  outcome,
}: {
  outcome: Exclude<CaseOutcome, { kind: "loaded" }> | null;
}) {
  const { t } = useTranslation("review");
  return (
    <div className="usa-section">
      <div className="grid-container">
        {outcome?.kind === "notFound" && (
          <AlertBanner type="info" slim>
            {t("case.notFound")}
          </AlertBanner>
        )}
        {outcome?.kind === "failed" && (
          <AlertBanner type="error" heading={t("errorHeading")}>
            {t("case.loadFailed")}
          </AlertBanner>
        )}
      </div>
    </div>
  );
}
