"use client";

import {
  ProcessList,
  ProcessListHeading,
  ProcessListItem,
} from "@trussworks/react-uswds";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import AlertBanner from "src/components/AlertBanner";
import ProtectedRoute from "src/components/ProtectedRoute";
import {
  Application,
  loadApplications,
  loadStates,
  nameOfState,
} from "src/lib/application";
import { formatDate } from "src/lib/dates";

interface Received {
  application: Application;
  stateName: string;
}

/** Shown after the PA submits or resubmits: a confirmation that the application was received, and what the state of qualifying license does next. */
function ReceivedPage() {
  const { t } = useTranslation("application");
  const router = useRouter();
  const [received, setReceived] = useState<Received | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let isLatestRequest = true;
    Promise.all([loadApplications(), loadStates()])
      .then(([applications, states]) => {
        const application = applications.find(
          (each) => each.status === "submitted",
        );
        if (!application) {
          router.replace("/application");
          return;
        }
        const stateName = nameOfState(
          states,
          application.qualifying_license_state_code,
        );
        if (isLatestRequest) setReceived({ application, stateName });
      })
      .catch(() => {
        if (isLatestRequest) setFailed(true);
      });
    return () => {
      isLatestRequest = false;
    };
  }, [router]);

  // The state's request for information stays on the application after the PA answers it, so a
  // submitted application that has one was resubmitted.
  const resubmitted = received?.application.request_note != null;
  const steps = resubmitted
    ? (["again1", "again2", "next3", "next4"] as const)
    : (["next1", "next2", "next3", "next4"] as const);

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
            {received && (
              <>
                <AlertBanner
                  type="success"
                  heading={t(
                    resubmitted
                      ? "received.resubmittedHeading"
                      : "received.heading",
                  )}
                  headingLevel="h1"
                >
                  {resubmitted
                    ? t("received.resubmitted", {
                        date: formatDate(String(received.application.sworn_at)),
                        state: received.stateName,
                      })
                    : t("received.applied", {
                        date: formatDate(
                          String(received.application.opened_at),
                        ),
                        state: received.stateName,
                      })}
                </AlertBanner>
                <h2>{t("received.nextHeading")}</h2>
                <ProcessList>
                  {steps.map((step) => (
                    <ProcessListItem key={step}>
                      <ProcessListHeading
                        type="p"
                        className="font-sans-lg text-normal"
                      >
                        {t(`received.${step}`, { state: received.stateName })}
                      </ProcessListHeading>
                    </ProcessListItem>
                  ))}
                </ProcessList>
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

/** The confirmation a signed-in PA sees after submitting their application. */
export default function Page() {
  return (
    <ProtectedRoute>
      <ReceivedPage />
    </ProtectedRoute>
  );
}
