"use client";

import { Button, Form, Label, Textarea } from "@trussworks/react-uswds";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { FormEvent, Suspense, useState } from "react";
import { useTranslation } from "react-i18next";

import CaseView from "src/app/applications/case/CaseView";
import { useApplicationCase } from "src/app/applications/case/useApplicationCase";
import AlertBanner from "src/components/AlertBanner";
import { CaseSection } from "src/components/CaseLayout";
import ErrorSummary from "src/components/ErrorSummary";
import ProtectedRoute from "src/components/ProtectedRoute";
import {
  type ApplicationCase,
  caseHref,
  requestInformation,
} from "src/lib/applicationReview";
import { formatDate } from "src/lib/dates";
import { leaveReviewNotice } from "src/lib/reviewNotice";

const NOTE_ID = "requestNote";
// The longest note the API accepts.
const MAX_NOTE_LENGTH = 4000;

/** The form where staff write what they need from the PA. Sending it returns them to the list, which says the request was sent. */
function RequestForm({
  application,
  stateCode,
}: {
  application: ApplicationCase;
  stateCode: string;
}) {
  const { t } = useTranslation("review");
  const router = useRouter();
  const [note, setNote] = useState("");
  const [problem, setProblem] = useState<"empty" | "failed" | null>(null);
  const [sending, setSending] = useState(false);
  const { name } = application;

  const send = (event: FormEvent) => {
    event.preventDefault();
    if (!note.trim()) {
      setProblem("empty");
      return;
    }
    setProblem(null);
    setSending(true);
    requestInformation(stateCode, application.id, note)
      .then((row) => {
        // The API gives the day to answer by on every application that waits on its PA.
        leaveReviewNotice({
          kind: "requested",
          name,
          answerBy: String(row.resubmit_by),
        });
        router.push("/applications");
      })
      .catch(() => {
        setProblem("failed");
        setSending(false);
      });
  };

  return (
    <CaseSection heading={t("request.heading")}>
      {problem === "empty" && (
        <ErrorSummary
          heading={t("request.errorHeading")}
          items={[{ id: NOTE_ID, message: t("request.noteRequired") }]}
        />
      )}
      {problem === "failed" && (
        <AlertBanner type="error" heading={t("errorHeading")}>
          {t("request.sendFailed")}
        </AlertBanner>
      )}
      <p className="text-base">{t("request.requiredNote")}</p>
      <Form onSubmit={send} large noValidate>
        <Label htmlFor={NOTE_ID} requiredMarker>
          {t("request.label", { name })}
        </Label>
        <div className="usa-hint" id={`${NOTE_ID}Hint`}>
          {t("request.hint", {
            name,
            date: formatDate(application.answer_by_if_asked),
          })}
        </div>
        <Textarea
          id={NOTE_ID}
          name={NOTE_ID}
          aria-describedby={`${NOTE_ID}Hint`}
          maxLength={MAX_NOTE_LENGTH}
          required
          error={problem === "empty"}
          value={note}
          onChange={(event) => setNote(event.target.value)}
        />
        <Button type="submit" disabled={sending}>
          {t("request.send")}
        </Button>
        <p>
          <Link className="usa-link" href={caseHref(application.id)}>
            {t("request.cancel")}
          </Link>
        </p>
      </Form>
    </CaseSection>
  );
}

/** The application with the request form under it, or a note that the caller may not ask now. */
function RequestInformationPage() {
  const { t } = useTranslation("review");
  return (
    <CaseView outcome={useApplicationCase()}>
      {(application, stateCode) =>
        application.may_review ? (
          <RequestForm application={application} stateCode={stateCode} />
        ) : (
          <CaseSection heading={t("request.heading")}>
            <AlertBanner type="info" slim>
              {t("request.mayNotAsk")}
            </AlertBanner>
          </CaseSection>
        )
      }
    </CaseView>
  );
}

/** The page where a state's staff ask a PA for more information on an application. */
export default function Page() {
  return (
    <ProtectedRoute>
      <Suspense>
        <RequestInformationPage />
      </Suspense>
    </ProtectedRoute>
  );
}
