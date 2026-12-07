import { useTranslation } from "react-i18next";

import AlertBanner from "src/components/AlertBanner";

/** The settings couldn't be read. */
export default function LoadFailed() {
  const { t } = useTranslation("settings");
  return (
    <AlertBanner type="error" heading={t("errors.heading")}>
      {t("errors.load")}
    </AlertBanner>
  );
}
