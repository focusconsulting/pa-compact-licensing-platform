import { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import type { HeadingLevel } from "@trussworks/react-uswds";

import RecordCard from "src/components/RecordCard";
import StatusTag from "src/components/StatusTag";
import { formatDate } from "src/lib/dates";
import type { StatusByKind, StatusView } from "src/lib/status";

export interface LicenseCardProps {
  state: string;
  number: string;
  status: StatusByKind["license"];
  /** ISO date. */
  expires: string;
  /** Who the card is shown to: `"staff"` to show the status the API computes. The default shows only Active or Inactive. */
  view?: StatusView;
  discipline?: string;
  /** The free-text status line the state can write. */
  note?: string;
  actions?: ReactNode;
  headingLevel?: HeadingLevel;
}

/** A card for a PA's qualifying license, modelled on CompactConnect's LicenseCard. */
export default function LicenseCard({
  state,
  number,
  status,
  expires,
  view,
  discipline,
  note,
  actions,
  headingLevel = "h3",
}: LicenseCardProps) {
  const { t } = useTranslation("common");
  return (
    <RecordCard
      heading={state}
      headingLevel={headingLevel}
      status={<StatusTag kind="license" status={status} view={view} />}
      fields={[
        [t("card.licenseNumber"), number],
        [t("card.expires"), formatDate(expires)],
        [t("card.discipline"), discipline],
      ]}
      note={note}
      actions={actions}
    />
  );
}
