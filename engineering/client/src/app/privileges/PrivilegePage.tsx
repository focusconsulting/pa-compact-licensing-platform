import { ReactNode } from "react";

import AlertBanner from "src/components/AlertBanner";
import StepIndicator from "src/components/StepIndicator";
import { useTranslation } from "react-i18next";

interface PrivilegePageProps {
  /** The wizard step the page is, from 0; left out on a page outside the steps. */
  step?: number;
  failed: boolean;
  /** Wider than the other pages, for the list of states beside the selected states. */
  wide?: boolean;
  children: ReactNode;
}

/** The frame every page of the privilege application shares: the steps, and the message shown when the page could not load. */
export default function PrivilegePage({
  step,
  failed,
  wide = false,
  children,
}: PrivilegePageProps) {
  const { t } = useTranslation("privileges");
  return (
    <div className="usa-section">
      <div className="grid-container">
        <div className="grid-row">
          <div
            className={wide ? "grid-col-12" : "grid-col-12 desktop:grid-col-8"}
          >
            {step !== undefined && (
              <StepIndicator
                steps={[
                  t("steps.states"),
                  t("steps.attestations"),
                  t("steps.pay"),
                ]}
                current={step}
              />
            )}
            {failed && (
              <AlertBanner type="error" heading={t("errors.heading")}>
                {t("errors.load")}
              </AlertBanner>
            )}
            {children}
          </div>
        </div>
      </div>
    </div>
  );
}
