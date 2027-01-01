"use client";

import { Button } from "@trussworks/react-uswds";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Suspense, useState } from "react";
import { useTranslation } from "react-i18next";

import NoCaseToShow from "src/app/applications/case/NoCaseToShow";
import { useApplicationCase } from "src/app/applications/case/useApplicationCase";
import AlertBanner from "src/components/AlertBanner";
import CaseLayout from "src/components/CaseLayout";
import ProtectedRoute from "src/components/ProtectedRoute";
import {
  type ApplicationCase,
  applicationCaseHref,
  withdrawApplication,
} from "src/lib/applicationReview";
import { formatDate } from "src/lib/dates";
import { storeReviewNoticeForApplicationList } from "src/lib/reviewNotice";

/** What withdrawing does, with the button that does it. Withdrawing returns staff to the list, which says the application was withdrawn. */
function ConfirmWithdrawal({
  application,
  stateCode,
}: {
  application: ApplicationCase;
  stateCode: string;
}) {
  const { t } = useTranslation("review");
  const router = useRouter();
  const [failed, setFailed] = useState(false);
  const [withdrawing, setWithdrawing] = useState(false);
  const { name } = application;
  // The API gives the day to answer by on every application that waits on its PA.
  const answerBy = String(application.resubmit_by);

  const withdraw = () => {
    setFailed(false);
    setWithdrawing(true);
    withdrawApplication(stateCode, application.id)
      .then(() => {
        storeReviewNoticeForApplicationList({
          kind: "withdrawn",
          name,
          practitionerId: application.practitioner_id,
          answerBy,
        });
        router.push("/applications");
      })
      .catch(() => {
        setFailed(true);
        setWithdrawing(false);
      });
  };

  return (
    <>
      {failed && (
        <AlertBanner type="error" heading={t("errorHeading")}>
          {t("withdraw.failed", { name })}
        </AlertBanner>
      )}
      <p>{t("withdraw.text", { name, date: formatDate(answerBy) })}</p>
      <Button type="button" disabled={withdrawing} onClick={withdraw}>
        {t("withdraw.submit")}
      </Button>
      <p>
        <Link className="usa-link" href={applicationCaseHref(application.id)}>
          {t("withdraw.cancel")}
        </Link>
      </p>
    </>
  );
}

/** The question whether to withdraw the application, or a note that the caller may not withdraw it now. */
function WithdrawApplicationPage() {
  const { t } = useTranslation("review");
  const outcome = useApplicationCase();
  if (outcome?.kind !== "loaded") return <NoCaseToShow outcome={outcome} />;
  const { item: application, stateCode } = outcome;
  const { name } = application;
  return (
    <div className="usa-section">
      <div className="grid-container">
        <CaseLayout
          breadcrumbs={[
            { label: t("case.breadcrumbs.home"), href: "/dashboard" },
            { label: t("case.breadcrumbs.queue"), href: "/applications" },
          ]}
          title={t("withdraw.heading", { name })}
          recordName={name}
        >
          {application.may_withdraw ? (
            <ConfirmWithdrawal
              application={application}
              stateCode={stateCode}
            />
          ) : (
            <>
              <AlertBanner type="info" slim>
                {t("withdraw.mayNotWithdraw", { name })}
              </AlertBanner>
              <p>
                <Link
                  className="usa-link"
                  href={applicationCaseHref(application.id)}
                >
                  {t("withdraw.back")}
                </Link>
              </p>
            </>
          )}
        </CaseLayout>
      </div>
    </div>
  );
}

/** The page where a state's staff confirm that they want to withdraw an incomplete application. */
export default function Page() {
  return (
    <ProtectedRoute>
      <Suspense>
        <WithdrawApplicationPage />
      </Suspense>
    </ProtectedRoute>
  );
}
