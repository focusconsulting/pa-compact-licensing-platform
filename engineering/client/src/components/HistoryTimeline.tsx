import { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import DataTable from "src/components/DataTable";
import { formatDate } from "src/lib/dates";

export interface HistoryEvent {
  id: string;
  /** When it happened: an ISO date or timestamp. */
  on: string;
  /** What happened. */
  what: ReactNode;
  /** Who did it. */
  by: ReactNode;
}

export interface HistoryTimelineProps {
  events: HistoryEvent[];
  /** The table's name for screen readers; the section heading shows it on screen. */
  caption?: string;
}

/** The date an event happened, kept on one line. */
const dateCell = (event: HistoryEvent) => (
  <span className="text-no-wrap">{formatDate(event.on)}</span>
);

/**
 * A table of what happened to a record, newest first. Every page that shows a record's history
 * uses this component.
 */
export default function HistoryTimeline({
  events,
  caption,
}: HistoryTimelineProps) {
  const { t } = useTranslation("common");
  const newestFirst = [...events].sort(
    (earlier, later) => Date.parse(later.on) - Date.parse(earlier.on),
  );
  return (
    <DataTable
      caption={caption ?? t("history.heading")}
      rowKey={(event) => event.id}
      rows={newestFirst}
      columns={[
        {
          key: "on",
          header: t("history.date"),
          cell: dateCell,
        },
        { key: "what", header: t("history.what"), cell: (event) => event.what },
        { key: "by", header: t("history.by"), cell: (event) => event.by },
      ]}
    />
  );
}
