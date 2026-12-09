import { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Link, type HeadingLevel } from "@trussworks/react-uswds";

import RecordCard from "src/components/RecordCard";
import StatusTag from "src/components/StatusTag";
import { formatDate } from "src/lib/dates";
import type { StatusByKind, StatusView } from "src/lib/status";

export interface PrivilegeCardProps {
  state: string;
  number: string;
  status: StatusByKind["privilege"];
  /** The ISO date the privilege was issued. */
  activeFrom: string;
  /**
   * The ISO date the privilege expires. The public lookup gives it only for an active privilege,
   * so an expired privilege there says only "Expired".
   */
  expires?: string | null;
  /** Who the card is shown to: `"staff"` to show the status the API computes. The default shows only Active or Inactive. */
  view?: StatusView;
  /** Whether an inactive privilege gets a line of detail after its status. The public lookup turns it off, because it says no more than "Inactive". */
  inactiveQualifier?: boolean;
  discipline?: string;
  detailsHref?: string;
  actions?: ReactNode;
  headingLevel?: HeadingLevel;
}

/**
 * A card for one compact privilege, modelled on CompactConnect's PrivilegeCard.
 * A line of detail follows the status tag, and is red when the privilege has
 * expired.
 */
export default function PrivilegeCard({
  state,
  number,
  status,
  activeFrom,
  expires,
  view,
  inactiveQualifier = true,
  discipline,
  detailsHref,
  actions,
  headingLevel = "h3",
}: PrivilegeCardProps) {
  const { t } = useTranslation(["common", "status"]);
  // The line of detail after the status tag: when the privilege expires or expired, or that it
  // is inactive. A privilege under discipline has none, because the discipline field says why.
  function privilegeQualifier(): string | null {
    if (status === "encumbered") return null;
    if (status === "inactive")
      return inactiveQualifier ? t("status:privilegeQualifier.inactive") : null;
    if (expires)
      return t(`status:privilegeQualifier.${status}`, {
        date: formatDate(expires),
      });
    return status === "expired" ? t("status:privilege.expired") : null;
  }
  const qualifier = privilegeQualifier();
  return (
    <RecordCard
      heading={state}
      headingLevel={headingLevel}
      status={
        <>
          <StatusTag kind="privilege" status={status} view={view} />
          {qualifier && (
            <span
              className={`margin-left-1 ${status === "expired" ? "text-error-dark" : ""}`}
            >
              {qualifier}
            </span>
          )}
        </>
      }
      fields={[
        [t("card.activeFrom"), formatDate(activeFrom)],
        [t("card.privilegeNumber"), number],
        [t("card.discipline"), discipline],
      ]}
      actions={actions}
      footer={
        detailsHref && (
          <Link
            href={detailsHref}
            aria-label={`${t("card.viewDetails")} ${t("card.about", { record: state })}`}
          >
            {t("card.viewDetails")}
          </Link>
        )
      }
    />
  );
}
