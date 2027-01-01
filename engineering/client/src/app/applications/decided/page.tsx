"use client";

import type { TFunction } from "i18next";
import Link from "next/link";
import { useTranslation } from "react-i18next";

import ApplicationListPage from "src/app/applications/ApplicationListPage";
import { useStateApplications } from "src/app/applications/useStateApplications";
import type { Column } from "src/components/DataTable";
import ProtectedRoute from "src/components/ProtectedRoute";
import QueueList from "src/components/QueueList";
import StatusTag from "src/components/StatusTag";
import {
  type ApplicationRow,
  loadDecidedApplications,
  practitionerRecordHref,
} from "src/lib/applicationReview";
import { formatDate } from "src/lib/dates";

/** Returns the columns of the list of decided applications: the PA's name linked to their record, the dates, and the decision. */
function decidedApplicationsColumns(
  t: TFunction<"review">,
): Column<ApplicationRow>[] {
  return [
    {
      key: "name",
      header: t("columns.name"),
      cell: (row) => (
        <Link
          className="usa-link"
          href={practitionerRecordHref(row.practitioner_id)}
        >
          {row.name}
        </Link>
      ),
    },
    {
      key: "submitted",
      header: t("columns.submitted"),
      cell: (row) => formatDate(row.opened_at),
    },
    {
      key: "decision",
      header: t("columns.decision"),
      cell: (row) => (
        <StatusTag kind="application" status={row.status} view="staff" />
      ),
    },
    {
      key: "decided",
      header: t("columns.decided"),
      // A withdrawn application has no decision, so its date is the day it was withdrawn. The API gives every application in this list one of the two.
      cell: (row) => formatDate(String(row.withdrawn_at ?? row.decided_at)),
    },
  ];
}

/** The applications the signed-in user's state has decided and those withdrawn before a decision, newest first. */
function DecidedApplications() {
  const { t } = useTranslation("review");
  const applications = useStateApplications(loadDecidedApplications);
  const columns = decidedApplicationsColumns(t);
  return (
    <ApplicationListPage title={t("decided.title")} applications={applications}>
      {({ rows, total }, stateName) => (
        <>
          <QueueList
            heading={t("decided.heading")}
            columns={columns}
            rows={rows}
            rowKey={(row) => row.id}
            empty={t("decided.empty", { state: stateName })}
          />
          {total > rows.length && (
            <p>{t("queue.moreThanShown", { shown: rows.length, total })}</p>
          )}
          <p>
            <Link className="usa-link" href="/applications">
              {t("decided.back")}
            </Link>
          </p>
        </>
      )}
    </ApplicationListPage>
  );
}

/** The list of decided applications. */
export default function Page() {
  return (
    <ProtectedRoute>
      <DecidedApplications />
    </ProtectedRoute>
  );
}
