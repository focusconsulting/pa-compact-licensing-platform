"use client";

import { Accordion } from "@trussworks/react-uswds";
import type { TFunction } from "i18next";
import Link from "next/link";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import ApplicationListPage from "src/app/applications/ApplicationListPage";
import { useStateApplications } from "src/app/applications/useStateApplications";
import AlertBanner from "src/components/AlertBanner";
import type { Column } from "src/components/DataTable";
import EmptyState from "src/components/EmptyState";
import ProtectedRoute from "src/components/ProtectedRoute";
import QueueList from "src/components/QueueList";
import StatusTag from "src/components/StatusTag";
import {
  type ApplicationList,
  type ApplicationRow,
  applicationCaseHref,
  loadApplicationsToReview,
  practitionerRecordHref,
  statusForStaff,
} from "src/lib/applicationReview";
import { formatDate } from "src/lib/dates";
import {
  type ReviewNotice,
  readAndClearReviewNotice,
} from "src/lib/reviewNotice";

/** The steps of a review, in a closed or open accordion under the list they explain. */
function HowReviewingWorks({
  id,
  summary,
  steps,
  expanded,
}: {
  id: string;
  summary: string;
  steps: string[];
  expanded: boolean;
}) {
  const content = (
    <ol className="margin-y-0">
      {steps.map((step) => (
        <li key={step}>{step}</li>
      ))}
    </ol>
  );
  return (
    <Accordion
      bordered
      iconPosition="end"
      className="margin-bottom-4"
      items={[{ id, title: summary, content, expanded, headingLevel: "h3" }]}
    />
  );
}

/** Returns the columns of the list of applications to review, for `rows`. The days a PA has left to answer are shown only when some application waits on its PA. */
function applicationsToReviewColumns(
  t: TFunction<"review">,
  tCommon: TFunction<"common">,
  rows: ApplicationRow[],
): Column<ApplicationRow>[] {
  const daysLeft: Column<ApplicationRow> = {
    key: "daysLeft",
    header: t("columns.daysLeft"),
    cell: (row) =>
      row.resubmit_by &&
      (row.is_incomplete
        ? t("status.daysEnded", { date: formatDate(row.resubmit_by) })
        : t("status.daysLeft", {
            // The API gives the days left whenever it gives the day to answer by.
            count: Number(row.days_left),
            date: formatDate(row.resubmit_by),
          })),
  };
  return [
    {
      key: "name",
      header: t("columns.name"),
      cell: (row) => (
        <Link className="usa-link" href={applicationCaseHref(row.id)}>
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
      key: "status",
      header: t("columns.status"),
      cell: (row) =>
        row.requested_at ? (
          <>
            <StatusTag
              kind="application"
              status={statusForStaff(row)}
              view="staff"
            />
            {!row.is_incomplete && (
              <div>
                {t("status.askedOn", { date: formatDate(row.requested_at) })}
              </div>
            )}
          </>
        ) : (
          t("status.submitted")
        ),
    },
    ...(rows.some((row) => row.resubmit_by) ? [daysLeft] : []),
    {
      key: "age",
      header: tCommon("queue.age"),
      cell: (row) => tCommon("queue.days", { count: row.age_days }),
    },
  ];
}

/** The applications for PA Compact eligibility that wait on the state or on the PA. */
function EligibilityApplications({
  list,
  stateName,
}: {
  list: ApplicationList;
  stateName: string;
}) {
  const { t } = useTranslation("review");
  const { t: tCommon } = useTranslation("common");
  const { rows, total } = list;
  const columns = applicationsToReviewColumns(t, tCommon, rows);

  return (
    <>
      <QueueList
        heading={t("queue.eligibility.heading")}
        columns={columns}
        rows={rows}
        rowKey={(row) => row.id}
        empty={t("queue.eligibility.empty", { state: stateName })}
      />
      {total > rows.length && (
        <p>{t("queue.moreThanShown", { shown: rows.length, total })}</p>
      )}
      <HowReviewingWorks
        id="how-eligibility-review-works"
        summary={t("queue.eligibility.how.summary")}
        steps={[
          t("queue.eligibility.how.step1"),
          t("queue.eligibility.how.step2"),
          t("queue.eligibility.how.step3"),
          t("queue.eligibility.how.step4"),
          t("queue.eligibility.how.step5"),
        ]}
        expanded={rows.length > 0}
      />
    </>
  );
}

/** The section for Compact Privilege applications. It always shows an empty list, because this page loads only applications for eligibility. */
function PrivilegeApplications({ stateName }: { stateName: string }) {
  const { t } = useTranslation("review");
  const { t: tCommon } = useTranslation("common");
  return (
    <section className="margin-bottom-4">
      <h2>
        {tCommon("queue.heading", {
          heading: t("queue.privileges.heading"),
          count: 0,
        })}
      </h2>
      <EmptyState>
        {t("queue.privileges.empty", { state: stateName })}
      </EmptyState>
      <HowReviewingWorks
        id="how-privilege-review-works"
        summary={t("queue.privileges.how.summary")}
        steps={[
          t("queue.privileges.how.step1"),
          t("queue.privileges.how.step2", { state: stateName }),
          t("queue.privileges.how.step3"),
          t("queue.privileges.how.step4"),
        ]}
        expanded={false}
      />
    </section>
  );
}

/** A banner that says what staff just did to an application, shown once at the top of the list they return to. */
function ReviewNoticeBanner() {
  const { t } = useTranslation("review");
  const [notice, setNotice] = useState<ReviewNotice | null>(null);

  useEffect(() => {
    // React runs an effect twice in development. The second run finds nothing, and must not
    // clear what the first one read.
    const noticeFromReview = readAndClearReviewNotice();
    if (noticeFromReview) setNotice(noticeFromReview);
  }, []);

  if (!notice) return null;
  if (notice.kind === "requested") {
    return (
      <AlertBanner
        type="success"
        heading={t("notice.requested.heading", { name: notice.name })}
      >
        {t("notice.requested.text", {
          name: notice.name,
          date: formatDate(notice.answerBy),
        })}
      </AlertBanner>
    );
  }
  return (
    <AlertBanner
      type="success"
      heading={t(`notice.${notice.kind}.heading`, { name: notice.name })}
    >
      {notice.kind === "withdrawn"
        ? t("notice.withdrawn.text", {
            name: notice.name,
            date: formatDate(notice.answerBy),
          })
        : t(`notice.${notice.kind}.text`, {
            name: notice.name,
            state: notice.stateName,
          })}
      <span className="display-block">
        <Link
          className="usa-link"
          href={practitionerRecordHref(notice.practitionerId)}
        >
          {t("notice.viewRecord", { name: notice.name })}
        </Link>
      </span>
    </AlertBanner>
  );
}

/** The applications waiting on the signed-in user's state, for its staff. */
function ApplicationsToReview() {
  const { t } = useTranslation("review");
  const applications = useStateApplications(loadApplicationsToReview);
  return (
    <ApplicationListPage
      title={t("queue.title")}
      notice={<ReviewNoticeBanner />}
      applications={applications}
    >
      {(list, stateName) => (
        <>
          <EligibilityApplications list={list} stateName={stateName} />
          <PrivilegeApplications stateName={stateName} />
          <p>
            <Link className="usa-link" href="/applications/decided">
              {t("queue.viewDecided")}
            </Link>
          </p>
        </>
      )}
    </ApplicationListPage>
  );
}

/** The list of applications to review. */
export default function Page() {
  return (
    <ProtectedRoute>
      <ApplicationsToReview />
    </ProtectedRoute>
  );
}
