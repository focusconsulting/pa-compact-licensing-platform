import { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import type { StateApplications } from "src/app/applications/useStateApplications";
import AlertBanner from "src/components/AlertBanner";
import PageHeading from "src/components/PageHeading";
import type { ApplicationList } from "src/lib/applicationReview";

export interface ListPageProps {
  title: string;
  /** Shown above the heading, such as the result of what the user just did. */
  notice?: ReactNode;
  applications: StateApplications | null;
  /** Draws the page once its list has loaded. */
  children: (list: ApplicationList, stateName: string) => ReactNode;
}

/** The frame of a page that lists a state's applications: its heading, then the list, or why there is none. */
export default function ListPage({
  title,
  notice,
  applications,
  children,
}: ListPageProps) {
  const { t } = useTranslation("review");
  return (
    <div className="usa-section">
      <div className="grid-container">
        {notice}
        <PageHeading title={title} />
        {applications?.kind === "loaded" &&
          children(applications.list, applications.stateName)}
        {applications?.kind === "notStateStaff" && (
          <AlertBanner type="info" slim>
            {t("noAccess")}
          </AlertBanner>
        )}
        {applications?.kind === "failed" && (
          <AlertBanner type="error" heading={t("errorHeading")}>
            {t("queue.loadFailed")}
          </AlertBanner>
        )}
      </div>
    </div>
  );
}
