"use client";

import {
  CardGroup,
  ModalRef,
  ModalToggleButton,
} from "@trussworks/react-uswds";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import AlertBanner from "src/components/AlertBanner";
import ConfirmModal from "src/components/ConfirmModal";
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
  withdrawApplication,
} from "src/lib/application";
import { formatDate } from "src/lib/dates";

type ApplicationSummary = Dashboard["applications"][number];
/** One thing that happened to an application, such as being submitted, and when. */
type TimelineStep = ApplicationSummary["timeline"][number];
type QualifyingLicense = NonNullable<Dashboard["qualifying_license"]>;

/** A button that withdraws the application once the PA confirms in a dialog. `state` is the name of the state the application went to. */
function WithdrawButton({
  state,
  onWithdraw,
}: {
  state: string;
  onWithdraw: () => Promise<void>;
}) {
  const { t } = useTranslation("application");
  const modalRef = useRef<ModalRef>(null);
  return (
    <>
      <ModalToggleButton modalRef={modalRef} opener outline>
        {t("dashboard.withdraw")}
      </ModalToggleButton>
      <ConfirmModal
        id="withdraw-application"
        modalRef={modalRef}
        heading={t("dashboard.withdrawHeading")}
        confirmLabel={t("dashboard.withdrawConfirm")}
        cancelLabel={t("dashboard.withdrawCancel")}
        onConfirm={() => {
          void onWithdraw();
        }}
      >
        {t("dashboard.withdrawBody", { state })}
      </ConfirmModal>
    </>
  );
}

interface ApplicationHistoryProps {
  applications: ApplicationSummary[];
  stateNameForCode: (code: string) => string;
}

/** A table of everything that has happened to each of the PA's applications, newest first. */
function ApplicationHistory({
  applications,
  stateNameForCode,
}: ApplicationHistoryProps) {
  const { t } = useTranslation("application");
  const rows = applications
    .flatMap((application) =>
      application.timeline.map((step, index) => ({
        step,
        state: stateNameForCode(application.sql_state_code),
        key: `${application.id}-${index}`,
      })),
    )
    .sort((earlier, later) => later.step.at.localeCompare(earlier.step.at));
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
            cell: (row) => formatDate(row.step.at),
          },
          {
            key: "what",
            header: t("dashboard.historyWhat"),
            cell: (row) =>
              t(`dashboard.history.${row.step.kind}`, { state: row.state }),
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
  onWithdraw: () => Promise<void>;
}

/** Shown when the state has asked for more information: what it asked for, the date to resubmit by, and links to answer or withdraw. */
function InfoRequested({ application, state, onWithdraw }: ApplicationProps) {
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
          date: formatDate(informationRequest.at),
        })}
      </p>
      <p>
        {t("dashboard.resubmitBy", {
          state,
          date: formatDate(String(application.resubmit_by)),
        })}
      </p>
      <div className="bg-base-lightest border-1px border-base-lighter radius-md padding-2 margin-bottom-3">
        <h3 className="margin-top-0">
          {t("dashboard.noteHeading", { state })}
        </h3>
        <p className="margin-bottom-0">{informationRequest.note}</p>
      </div>
      <Link href="/application" className="usa-button">
        {t("dashboard.update")}
      </Link>
      <div className="margin-top-2">
        <WithdrawButton state={state} onWithdraw={onWithdraw} />
      </div>
    </>
  );
}

/** Where the PA's application stands: under review, withdrawn, not eligible, or waiting on information the state asked for. */
function ApplicationSection({
  application,
  state,
  onWithdraw,
}: ApplicationProps) {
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
        <InfoRequested
          application={application}
          state={state}
          onWithdraw={onWithdraw}
        />
      </>
    );
  }
  const latestStep = application.timeline.at(-1);
  let statusDate: string;
  if (latestStep?.kind === "resubmitted") {
    statusDate = t("dashboard.resubmittedOn", {
      date: formatNullableDate(latestStep.at),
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
          <WithdrawButton state={state} onWithdraw={onWithdraw} />
        </>
      )}
      {application.status === "withdrawn" && (
        <p>{t("dashboard.withdrawnText", { state })}</p>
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

interface EligibleProps {
  dashboard: Dashboard;
  stateNameForCode: (code: string) => string;
}

/** Shown to a PA a state has found eligible: their qualifying license and a card for each privilege. */
function EligibleSection({ dashboard, stateNameForCode }: EligibleProps) {
  const { t } = useTranslation(["application", "status"]);
  const license = dashboard.qualifying_license as QualifyingLicense;
  const state = stateNameForCode(license.state_code);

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
      {dashboard.privileges.length === 0 ? (
        <p>{t("dashboard.noPrivileges")}</p>
      ) : (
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
  // Raised to load the dashboard again after the PA withdraws.
  const [reloadCount, setReloadCount] = useState(0);
  const [failed, setFailed] = useState(false);
  const [withdrew, setWithdrew] = useState(false);
  const [withdrawFailed, setWithdrawFailed] = useState(false);

  useEffect(() => {
    let isLatestRequest = true;
    Promise.all([loadDashboard(), loadStates()])
      .then(([dashboard, states]) => {
        // `nameOfState` throws for a state code that is not listed. Calling it here fails the
        // load, so that showing the dashboard later cannot throw.
        [
          ...dashboard.applications.map(
            (application) => application.sql_state_code,
          ),
          ...dashboard.privileges.map(
            (privilege) => privilege.remote_state_code,
          ),
          dashboard.qualifying_license?.state_code,
        ].forEach((stateCode) => stateCode && nameOfState(states, stateCode));
        if (isLatestRequest) setLoaded({ dashboard, states });
      })
      .catch(() => {
        if (isLatestRequest) setFailed(true);
      });
    return () => {
      isLatestRequest = false;
    };
  }, [reloadCount]);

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

  async function withdraw(applicationId: string) {
    setWithdrawFailed(false);
    try {
      await withdrawApplication(applicationId);
      setWithdrew(true);
      setReloadCount((count) => count + 1);
    } catch {
      setWithdrawFailed(true);
    }
  }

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
            {withdrawFailed && (
              <AlertBanner type="error" heading={t("errors.heading")}>
                {t("errors.withdraw")}
              </AlertBanner>
            )}
            {withdrew && shownApplication?.status === "withdrawn" && (
              <AlertBanner
                type="success"
                heading={t("dashboard.withdrawnHeading")}
              >
                {t("dashboard.withdrawnAlert", {
                  date: formatDate(String(shownApplication.withdrawn_at)),
                  state: stateNameForCode(shownApplication.sql_state_code),
                })}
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
                    state={stateNameForCode(shownApplication.sql_state_code)}
                    onWithdraw={() => withdraw(shownApplication.id)}
                  />
                )}
                <ApplicationHistory
                  applications={applications}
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
