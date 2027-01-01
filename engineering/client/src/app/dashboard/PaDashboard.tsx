"use client";

import { CardGroup } from "@trussworks/react-uswds";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ReactNode, useEffect, useState } from "react";
import { Trans, useTranslation } from "react-i18next";

import AlertBanner from "src/components/AlertBanner";
import DataTable from "src/components/DataTable";
import PageHeading from "src/components/PageHeading";
import PrivilegeCard from "src/components/PrivilegeCard";
import StatusTag from "src/components/StatusTag";
import {
  Dashboard,
  State,
  loadDashboard,
  loadStates,
  nameOfState,
} from "src/lib/application";
import { formatDate } from "src/lib/dates";

type ApplicationSummary = Dashboard["applications"][number];
/** One thing that happened to an application, such as being submitted, and when. */
type TimelineStep = ApplicationSummary["timeline"][number];
type QualifyingLicense = NonNullable<Dashboard["qualifying_license"]>;
type PrivilegeRequest = Dashboard["privilege_requests"][number];

interface ApplicationHistoryProps {
  applications: ApplicationSummary[];
  privilegeRequests: PrivilegeRequest[];
  stateNameForCode: (code: string) => string;
}

/** A table of everything that has happened to each of the PA's applications, and each privilege request they paid for, newest first. */
function ApplicationHistory({
  applications,
  privilegeRequests,
  stateNameForCode,
}: ApplicationHistoryProps) {
  const { t } = useTranslation("application");
  const rows = [
    ...applications.flatMap((application) =>
      application.timeline.map((step, index) => ({
        happenedAt: step.happened_at,
        kind: step.kind,
        state: stateNameForCode(application.qualifying_license_state_code),
        key: `${application.id}-${index}`,
      })),
    ),
    ...privilegeRequests
      .filter((request) => request.submitted_at)
      .map((request) => ({
        happenedAt: String(request.submitted_at),
        kind: "privilege_requested" as const,
        state: stateNameForCode(request.remote_state_code),
        key: request.id,
      })),
  ].sort(
    // Compared as times, not as text: a time with a fraction of a second sorts differently as text.
    (earlier, later) =>
      Date.parse(later.happenedAt) - Date.parse(earlier.happenedAt),
  );
  if (rows.length === 0) return null;
  return (
    <>
      <h2>{t("dashboard.historyHeading")}</h2>
      <DataTable
        caption={t("dashboard.historyHeading")}
        rows={rows}
        rowKey={(row) => row.key}
        columns={[
          {
            key: "date",
            header: t("dashboard.historyDate"),
            cell: (row) => formatDate(row.happenedAt),
          },
          {
            key: "what",
            header: t("dashboard.historyWhat"),
            cell: (row) =>
              t(`dashboard.history.${row.kind}`, { state: row.state }),
          },
        ]}
      />
    </>
  );
}

interface ApplicationProps {
  application: ApplicationSummary;
  /** The name of the state the application went to. */
  state: string;
}

/** Shown when the state has asked for more information: what it asked for, the date to resubmit by, and a link to answer. */
function InfoRequested({ application, state }: ApplicationProps) {
  const { t } = useTranslation("application");
  const informationRequest = application.timeline.findLast(
    (step) => step.kind === "info_requested",
  ) as TimelineStep;
  return (
    <>
      <p>
        <StatusTag kind="application" status="info_requested" />{" "}
        {t("dashboard.askedOn", {
          state,
          date: formatDate(informationRequest.happened_at),
        })}
      </p>
      <ul className="usa-list">
        <li>{t("dashboard.readNote", { state })}</li>
        <li>
          {t("dashboard.resubmitBy", {
            state,
            date: formatDate(String(application.resubmit_by)),
          })}
        </li>
      </ul>
      <div className="bg-base-lightest border-1px border-base-lighter radius-md padding-2 margin-bottom-3">
        <h3 className="margin-top-0">
          {t("dashboard.noteHeading", { state })}
        </h3>
        <p className="margin-bottom-0">{informationRequest.note}</p>
      </div>
      <Link href="/application" className="usa-button">
        {t("dashboard.update")}
      </Link>
    </>
  );
}

/** Shown when the application was withdrawn: why, and how to apply again. The API gives `resubmit_by` only when the state withdrew an application whose request for information went unanswered. */
function WithdrawnExplanation({ application, state }: ApplicationProps) {
  const { t } = useTranslation("application");
  const informationRequest = application.timeline.findLast(
    (step) => step.kind === "info_requested",
  );
  return (
    <ul className="usa-list">
      {application.resubmit_by && informationRequest && (
        <>
          <li>
            {t("dashboard.withdrawnAsked", {
              state,
              date: formatDate(informationRequest.happened_at),
            })}
          </li>
          <li>
            {t("dashboard.withdrawnIncomplete", {
              state,
              date: formatDate(String(application.resubmit_by)),
            })}
          </li>
        </>
      )}
      <li>{t("dashboard.applyAgain")}</li>
    </ul>
  );
}

/** Shown when the state rescinded the PA's eligibility: that their privileges ended, and how to appeal. */
function Rescinded({ state }: { state: string }) {
  const { t } = useTranslation("application");
  return (
    <ul className="usa-list">
      <li>{t("dashboard.rescindedPrivileges")}</li>
      <li>{t("dashboard.rescindedAppeal", { state })}</li>
    </ul>
  );
}

/** Where the PA's application stands: under review, withdrawn, not eligible, no longer eligible, or waiting on information the state asked for. */
function ApplicationSection({ application, state }: ApplicationProps) {
  const { t } = useTranslation("application");
  const formatNullableDate = (value?: string | null) =>
    formatDate(String(value));
  const heading = (
    <>
      <h2>{t("dashboard.applicationHeading")}</h2>
      <p>
        {t("dashboard.stateLicense", {
          state,
          license: application.claimed_license_number,
        })}
      </p>
    </>
  );
  if (application.status === "info_requested") {
    return (
      <>
        {heading}
        <InfoRequested application={application} state={state} />
      </>
    );
  }
  const latestStep = application.timeline.at(-1);
  let statusDate: string;
  if (latestStep?.kind === "resubmitted") {
    statusDate = t("dashboard.resubmittedOn", {
      date: formatNullableDate(latestStep.happened_at),
    });
  } else if (application.status === "submitted") {
    statusDate = t("dashboard.sent", {
      state,
      date: formatNullableDate(application.opened_at),
    });
  } else if (application.status === "withdrawn") {
    statusDate = t("dashboard.withdrawnOn", {
      date: formatNullableDate(application.withdrawn_at),
    });
  } else if (application.status === "eligibility_withdrawn") {
    statusDate = t("dashboard.rescindedOn", {
      state,
      date: formatNullableDate(application.eligibility_withdrawn_at),
    });
  } else {
    statusDate = t("dashboard.decidedOn", {
      state,
      date: formatNullableDate(application.decided_at),
    });
  }

  return (
    <>
      {heading}
      <p>
        <StatusTag kind="application" status={application.status} />{" "}
        {statusDate}
      </p>
      {application.status === "submitted" && (
        <>
          <p>{t("dashboard.reviewChecks", { state })}</p>
          <p>{t("dashboard.reviewEmail", { state })}</p>
        </>
      )}
      {application.status === "withdrawn" && (
        <WithdrawnExplanation application={application} state={state} />
      )}
      {application.status === "eligibility_withdrawn" && (
        <Rescinded state={state} />
      )}
      {application.status === "denied" && (
        <>
          <p>{t("dashboard.deniedAppeal", { state })}</p>
          <p>{t("dashboard.deniedAgain", { state })}</p>
        </>
      )}
    </>
  );
}

// The statuses of the privilege requests the dashboard lists. An issued request is left out:
// the privilege it granted has its own card.
const LISTED_REQUEST_STATUSES: PrivilegeRequest["status"][] = [
  "pending_payment",
  "submitted",
  "denied",
];

/** Returns whether any of `requests` is in a status the dashboard lists. */
const hasListedPrivilegeRequest = (requests: PrivilegeRequest[]) =>
  requests.some((request) => LISTED_REQUEST_STATUSES.includes(request.status));

/** One privilege request, under the name of the state it asks for a privilege in. */
function PrivilegeRequestSection({
  request,
  state,
  children,
}: {
  request: PrivilegeRequest;
  state: string;
  children: ReactNode;
}) {
  return (
    <section
      aria-labelledby={`request-${request.id}`}
      className="margin-bottom-3"
    >
      <h3 id={`request-${request.id}`} className="text-normal">
        {state}
      </h3>
      {children}
    </section>
  );
}

interface PrivilegeRequestsProps {
  requests: PrivilegeRequest[];
  stateNameForCode: (code: string) => string;
}

/** Each privilege request awaiting payment, with one button to pay them all, then each submitted request, then each denied one. */
function PrivilegeRequests({
  requests,
  stateNameForCode,
}: PrivilegeRequestsProps) {
  const { t } = useTranslation("application");
  /** Returns the requests in `status`. */
  const requestsWithStatus = (status: PrivilegeRequest["status"]) =>
    requests.filter((request) => request.status === status);
  const requestsAwaitingPayment = requestsWithStatus("pending_payment");
  return (
    <>
      {requestsAwaitingPayment.map((request) => {
        const state = stateNameForCode(request.remote_state_code);
        return (
          <PrivilegeRequestSection
            key={request.id}
            request={request}
            state={state}
          >
            <p>
              <StatusTag kind="privilegeRequest" status="pending_payment" />{" "}
              {t("dashboard.awaitingPayment", { state })}
            </p>
          </PrivilegeRequestSection>
        );
      })}
      {requestsAwaitingPayment.length > 0 && (
        <Link
          href="/privileges/checkout"
          className="usa-button margin-bottom-4"
        >
          {t("dashboard.reviewAndPay")}
        </Link>
      )}
      {requestsWithStatus("submitted").map((request) => {
        const state = stateNameForCode(request.remote_state_code);
        return (
          <PrivilegeRequestSection
            key={request.id}
            request={request}
            state={state}
          >
            <p>
              <StatusTag kind="privilegeRequest" status="submitted" />{" "}
              {t("dashboard.requestSent", {
                state,
                date: formatDate(String(request.submitted_at)),
              })}
            </p>
            <ul className="usa-list">
              <li>{t("dashboard.notIssued")}</li>
              <li>
                <Trans
                  t={t}
                  i18nKey="dashboard.dontPractice"
                  values={{ state }}
                  components={{ bold: <strong /> }}
                />
              </li>
              <li>{t("dashboard.mayContact", { state })}</li>
            </ul>
          </PrivilegeRequestSection>
        );
      })}
      {requestsWithStatus("denied").map((request) => (
        <PrivilegeRequestSection
          key={request.id}
          request={request}
          state={stateNameForCode(request.remote_state_code)}
        >
          <p>
            <StatusTag kind="privilegeRequest" status="denied" />
          </p>
        </PrivilegeRequestSection>
      ))}
    </>
  );
}

interface EligibleProps {
  dashboard: Dashboard;
  stateNameForCode: (code: string) => string;
}

/** Shown to a PA a state has found eligible: their qualifying license and a card for each privilege. */
function EligibleSection({ dashboard, stateNameForCode }: EligibleProps) {
  const { t } = useTranslation(["application", "status"]);
  const license = dashboard.qualifying_license as QualifyingLicense;
  const state = stateNameForCode(license.state_code);
  const requests = dashboard.privilege_requests;
  const hasRequestAwaitingPayment = requests.some(
    (request) => request.status === "pending_payment",
  );
  const canApply =
    dashboard.primary_action.kind === "apply_for_privileges" &&
    dashboard.primary_action.available;

  return (
    <>
      <h2>{t("dashboard.licenseHeading")}</h2>
      <p>
        {t("dashboard.licenseLine", {
          state,
          license: license.license_number,
          status: t(
            `status:license.${license.status}` as "status:license.active",
          ),
          date: formatDate(String(license.expires_on)),
        })}
      </p>
      <p>
        <StatusTag kind="application" status="eligible" />{" "}
        {t("dashboard.verified", {
          state,
          date: formatDate(String(license.verified_at)),
        })}
      </p>
      <h2>{t("dashboard.privilegesHeading")}</h2>
      {dashboard.privileges.length === 0 &&
        !hasListedPrivilegeRequest(requests) && (
          <p>{t("dashboard.noPrivileges")}</p>
        )}
      <PrivilegeRequests
        requests={requests}
        stateNameForCode={stateNameForCode}
      />
      {dashboard.privileges.length > 0 && (
        <CardGroup>
          {dashboard.privileges.map((privilege) => (
            <PrivilegeCard
              key={privilege.id}
              state={stateNameForCode(privilege.remote_state_code)}
              number={privilege.privilege_number}
              status={privilege.status as "active"}
              activeFrom={privilege.issued_at}
              expires={privilege.expires_on}
              headingLevel="h3"
            />
          ))}
        </CardGroup>
      )}
      {canApply && (
        <p className="margin-top-4">
          <Link
            href="/privileges"
            className={
              hasRequestAwaitingPayment
                ? "usa-button usa-button--outline"
                : "usa-button"
            }
          >
            {t("dashboard.applyForPrivileges")}
          </Link>
        </p>
      )}
    </>
  );
}

/** The signed-in PA's dashboard: where their application stands, or their license and privileges. It is loaded from the API on each visit. */
export default function PaDashboard() {
  const { t } = useTranslation("application");
  const router = useRouter();
  const [loaded, setLoaded] = useState<{
    dashboard: Dashboard;
    states: State[];
  } | null>(null);
  const [failed, setFailed] = useState(false);

  // Loaded once, when the dashboard is first shown, so no later load can be answered out of turn.
  useEffect(() => {
    Promise.all([loadDashboard(), loadStates()])
      .then(([dashboard, states]) => {
        // `nameOfState` throws for a state code that is not listed. Calling it here fails the
        // load, so that showing the dashboard later cannot throw.
        [
          ...dashboard.applications.map(
            (application) => application.qualifying_license_state_code,
          ),
          ...dashboard.privileges.map(
            (privilege) => privilege.remote_state_code,
          ),
          ...dashboard.privilege_requests.map(
            (request) => request.remote_state_code,
          ),
          dashboard.qualifying_license?.state_code,
        ].forEach((stateCode) => stateCode && nameOfState(states, stateCode));
        setLoaded({ dashboard, states });
      })
      .catch(() => {
        setFailed(true);
      });
  }, []);

  const applications = loaded?.dashboard.applications ?? [];
  const eligibleApplication = applications.find(
    (application) => application.status === "eligible",
  );
  const shownApplication = eligibleApplication ?? applications[0];
  // A PA with a draft, or with no application who may start one, belongs on the application form.
  const redirectToApplicationForm =
    loaded !== null &&
    (shownApplication
      ? shownApplication.status === "draft"
      : loaded.dashboard.primary_action.available);

  useEffect(() => {
    if (redirectToApplicationForm) router.replace("/application");
  }, [redirectToApplicationForm, router]);

  // Called only after loading, which already checked that every state the dashboard shows is listed.
  const stateNameForCode = (code: string) =>
    nameOfState((loaded as { states: State[] }).states, code);

  return (
    <div className="usa-section">
      <div className="grid-container">
        <div className="grid-row">
          <div className="grid-col-12 desktop:grid-col-8">
            {failed && (
              <AlertBanner type="error" heading={t("errors.heading")}>
                {t("errors.load")}
              </AlertBanner>
            )}
            {loaded && !shownApplication && !redirectToApplicationForm && (
              <>
                <PageHeading title={t("dashboard.title")} />
                <p>{t("dashboard.barred")}</p>
              </>
            )}
            {loaded && shownApplication && !redirectToApplicationForm && (
              <>
                <PageHeading title={t("dashboard.title")} />
                {eligibleApplication ? (
                  <EligibleSection
                    dashboard={loaded.dashboard}
                    stateNameForCode={stateNameForCode}
                  />
                ) : (
                  <ApplicationSection
                    application={shownApplication}
                    state={stateNameForCode(
                      shownApplication.qualifying_license_state_code,
                    )}
                  />
                )}
                <ApplicationHistory
                  applications={applications}
                  privilegeRequests={loaded.dashboard.privilege_requests}
                  stateNameForCode={stateNameForCode}
                />
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
