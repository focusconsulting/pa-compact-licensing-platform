"use client";

import {
  CardGroup,
  ModalRef,
  ModalToggleButton,
} from "@trussworks/react-uswds";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import AlertBanner from "src/components/AlertBanner";
import ConfirmModal from "src/components/ConfirmModal";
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
type QualifyingLicense = NonNullable<Dashboard["qualifying_license"]>;

/** The statuses the dashboard does not show. A PA whose application has one is sent to the application form. */
const STATUSES_EDITED_ON_APPLICATION_FORM = new Set<
  ApplicationSummary["status"]
>(["draft", "info_requested"]);

interface ApplicationProps {
  application: ApplicationSummary;
  /** The name of the state the application went to. */
  state: string;
  onWithdraw: () => Promise<void>;
}

/** Where the PA's application stands: under review, withdrawn, or not eligible. */
function ApplicationSection({
  application,
  state,
  onWithdraw,
}: ApplicationProps) {
  const { t } = useTranslation("application");
  const modalRef = useRef<ModalRef>(null);
  const formatNullableDate = (value?: string | null) =>
    formatDate(String(value));
  let statusDate: string;
  if (application.status === "submitted") {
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
      <h2>{t("dashboard.applicationHeading")}</h2>
      <p>
        {t("dashboard.stateLicense", {
          state,
          license: application.claimed_license_number,
        })}
      </p>
      <p>
        <StatusTag kind="application" status={application.status} />{" "}
        {statusDate}
      </p>
      {application.status === "submitted" && (
        <>
          <p>{t("dashboard.reviewChecks", { state })}</p>
          <p>{t("dashboard.reviewEmail", { state })}</p>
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
  // A PA with a draft or a request for information to answer, or with no application who may
  // start one, belongs on the application form.
  const redirectToApplicationForm =
    loaded !== null &&
    (shownApplication
      ? STATUSES_EDITED_ON_APPLICATION_FORM.has(shownApplication.status)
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
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
