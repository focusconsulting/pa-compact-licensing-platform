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
import { practitionerRecordHref } from "src/lib/applicationReview";
import {
  type RecordWithStates,
  loadRecordWithStates,
  rescindEligibility,
} from "src/lib/practitionerRecord";
import { leaveRescissionNotice } from "src/lib/rescissionNotice";
import { useItemFromAddress } from "src/lib/useItemFromAddress";

const REASON_FIELD_ID = "rescissionReason";
// The longest reason the API accepts.
const MAX_REASON_LENGTH = 4000;

/** What went wrong with the last try: no reason given, or the API refused. */
type RescindProblem = "noReason" | "refused" | null;

/** Sends the reason, then leaves a notice for the PA's record and goes there. Returns what went wrong, whether a request is under way, and the submit handler. */
function useRescindEligibility(
  practitionerId: string,
  applicationId: string,
  stateCode: string,
  reason: string,
) {
  const router = useRouter();
  const [problem, setProblem] = useState<RescindProblem>(null);
  const [rescinding, setRescinding] = useState(false);

  const submitRescission = (event: FormEvent) => {
    event.preventDefault();
    if (!reason.trim()) {
      setProblem("noReason");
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
        router.push(practitionerRecordHref(practitionerId));
      })
      .catch(() => {
        setProblem("refused");
        setRescinding(false);
      });
  };
  return { problem, rescinding, submitRescission };
}

/** What rescinding does, and the form for the reason. Rescinding returns staff to the PA's record, which says it was recorded. */
function RescindForm({
  practitionerId,
  applicationId,
  practitionerName,
  decidingStateName,
  stateCode,
}: {
  practitionerId: string;
  applicationId: string;
  practitionerName: string;
  decidingStateName: string;
  stateCode: string;
}) {
  const { t } = useTranslation("review");
  const [reason, setReason] = useState("");
  const { problem, rescinding, submitRescission } = useRescindEligibility(
    practitionerId,
    applicationId,
    stateCode,
    reason,
  );

  return (
    <>
      {problem === "noReason" && (
        <ErrorSummary
          heading={t("rescind.errorHeading")}
          items={[
            { id: REASON_FIELD_ID, message: t("rescind.reasonRequired") },
          ]}
        />
      )}
      {problem === "refused" && (
        <AlertBanner type="error" heading={t("errorHeading")}>
          {t("rescind.failed", { name: practitionerName })}
        </AlertBanner>
      )}
      <p>
        {t("rescind.text", {
          name: practitionerName,
          state: decidingStateName,
        })}
      </p>
      <p className="text-base">{t("rescind.requiredNote")}</p>
      <Form onSubmit={submitRescission} large noValidate>
        <Label htmlFor={REASON_FIELD_ID} requiredMarker>
          {t("rescind.label")}
        </Label>
        <div className="usa-hint" id={`${REASON_FIELD_ID}Hint`}>
          {t("rescind.hint", { name: practitionerName })}
        </div>
        <Textarea
          id={REASON_FIELD_ID}
          name={REASON_FIELD_ID}
          aria-describedby={`${REASON_FIELD_ID}Hint`}
          maxLength={MAX_REASON_LENGTH}
          required
          error={problem === "noReason"}
          value={reason}
          onChange={(event) => setReason(event.target.value)}
        />
        <Button type="submit" disabled={rescinding}>
          {t("rescind.submit")}
        </Button>
        <p>
          <Link
            className="usa-link"
            href={practitionerRecordHref(practitionerId)}
          >
            {t("rescind.cancel")}
          </Link>
        </p>
      </Form>
    </>
  );
}

/** The question whether to rescind the PA's eligibility, or a note that the caller may not. */
function RescindQuestion({
  recordWithStates: { record, decidingStateName },
  stateCode,
}: {
  recordWithStates: RecordWithStates;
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
          practitionerName={name}
          decidingStateName={decidingStateName}
          stateCode={stateCode}
        />
      ) : (
        <>
          <AlertBanner type="info" slim>
            {t("rescind.mayNotRescind")}
          </AlertBanner>
          <p>
            <Link className="usa-link" href={practitionerRecordHref(id)}>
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
  const outcome = useItemFromAddress(loadRecordWithStates);
  if (outcome?.kind !== "loaded") return <NoRecordToShow outcome={outcome} />;
  return (
    <div className="usa-section">
      <div className="grid-container">
        <RescindQuestion
          recordWithStates={outcome.item}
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
