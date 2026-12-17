"use client";

import { Button, Form, Label, Textarea } from "@trussworks/react-uswds";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { FormEvent, Suspense, useState } from "react";
import { useTranslation } from "react-i18next";

import NoRecordToShow from "src/app/practitioners/record/NoRecordToShow";
import AlertBanner from "src/components/AlertBanner";
import CaseLayout from "src/components/CaseLayout";
import ErrorSummary from "src/components/ErrorSummary";
import ProtectedRoute from "src/components/ProtectedRoute";
import { recordHref } from "src/lib/applicationReview";
import {
  type RecordWithStates,
  loadRecordWithStates,
  rescindEligibility,
} from "src/lib/practitionerRecord";
import { leaveRescissionNotice } from "src/lib/rescissionNotice";
import { useRecordFromAddress } from "src/lib/useRecordFromAddress";

const REASON_ID = "rescissionReason";
// The longest reason the API accepts.
const MAX_REASON_LENGTH = 4000;

/** What rescinding does, and the form for the reason. Rescinding returns staff to the PA's record, which says it was recorded. */
function RescindForm({
  practitionerId,
  applicationId,
  name,
  stateName,
  stateCode,
}: {
  practitionerId: string;
  applicationId: string;
  /** The PA's name. */
  name: string;
  stateName: string;
  stateCode: string;
}) {
  const { t } = useTranslation("review");
  const router = useRouter();
  const [reason, setReason] = useState("");
  const [problem, setProblem] = useState<"empty" | "failed" | null>(null);
  const [rescinding, setRescinding] = useState(false);

  const rescind = (event: FormEvent) => {
    event.preventDefault();
    if (!reason.trim()) {
      setProblem("empty");
      return;
    }
    setProblem(null);
    setRescinding(true);
    rescindEligibility(stateCode, applicationId, reason)
      .then((result) => {
        leaveRescissionNotice({
          practitionerId,
          privilegeStateCodes: result.privilege_state_codes,
        });
        router.push(recordHref(practitionerId));
      })
      .catch(() => {
        setProblem("failed");
        setRescinding(false);
      });
  };

  return (
    <>
      {problem === "empty" && (
        <ErrorSummary
          heading={t("rescind.errorHeading")}
          items={[{ id: REASON_ID, message: t("rescind.reasonRequired") }]}
        />
      )}
      {problem === "failed" && (
        <AlertBanner type="error" heading={t("errorHeading")}>
          {t("rescind.failed", { name })}
        </AlertBanner>
      )}
      <p>{t("rescind.text", { name, state: stateName })}</p>
      <p className="text-base">{t("rescind.requiredNote")}</p>
      <Form onSubmit={rescind} large noValidate>
        <Label htmlFor={REASON_ID} requiredMarker>
          {t("rescind.label")}
        </Label>
        <div className="usa-hint" id={`${REASON_ID}Hint`}>
          {t("rescind.hint", { name })}
        </div>
        <Textarea
          id={REASON_ID}
          name={REASON_ID}
          aria-describedby={`${REASON_ID}Hint`}
          maxLength={MAX_REASON_LENGTH}
          required
          error={problem === "empty"}
          value={reason}
          onChange={(event) => setReason(event.target.value)}
        />
        <Button type="submit" disabled={rescinding}>
          {t("rescind.submit")}
        </Button>
        <p>
          <Link className="usa-link" href={recordHref(practitionerId)}>
            {t("rescind.cancel")}
          </Link>
        </p>
      </Form>
    </>
  );
}

/** The question whether to rescind the PA's eligibility, or a note that the caller may not. */
function RescindQuestion({
  loaded: { record, decidingStateName },
  stateCode,
}: {
  loaded: RecordWithStates;
  stateCode: string;
}) {
  const { t } = useTranslation("review");
  const { id, name, application } = record;
  return (
    <CaseLayout
      breadcrumbs={[
        { label: t("case.breadcrumbs.home"), href: "/dashboard" },
        // The list of PA records is not built yet, so this is not a link.
        { label: t("record.breadcrumb") },
      ]}
      title={t("rescind.heading", { name })}
      recordName={name}
    >
      {application?.may_withdraw_eligibility ? (
        <RescindForm
          practitionerId={id}
          applicationId={application.id}
          name={name}
          stateName={decidingStateName}
          stateCode={stateCode}
        />
      ) : (
        <>
          <AlertBanner type="info" slim>
            {t("rescind.mayNotRescind")}
          </AlertBanner>
          <p>
            <Link className="usa-link" href={recordHref(id)}>
              {t("rescind.back")}
            </Link>
          </p>
        </>
      )}
    </CaseLayout>
  );
}

/** Loads the record of the PA named in the address, then asks the question. */
function RescindEligibilityPage() {
  const outcome = useRecordFromAddress(loadRecordWithStates);
  if (outcome?.kind !== "loaded") return <NoRecordToShow outcome={outcome} />;
  return (
    <div className="usa-section">
      <div className="grid-container">
        <RescindQuestion
          loaded={outcome.record}
          stateCode={outcome.stateCode}
        />
      </div>
    </div>
  );
}

/** The page where staff of the state that found a PA eligible rescind that eligibility. */
export default function Page() {
  return (
    <ProtectedRoute>
      <Suspense>
        <RescindEligibilityPage />
      </Suspense>
    </ProtectedRoute>
  );
}
