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
  applicationCaseHref,
  requestInformation,
} from "src/lib/applicationReview";
import { formatDate } from "src/lib/dates";
import { storeReviewNoticeForApplicationList } from "src/lib/reviewNotice";

const REQUEST_NOTE_INPUT_ID = "requestNote";
// The longest note the API accepts. It must match the `max_length` of `note` in
// `InformationRequestCreate`, in `engineering/api/licensing_api/routes/application_review_actions.py`;
// nothing checks that it does.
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
  const [isSending, setIsSending] = useState(false);
  const { name } = application;

  /** Sends the note to the API, unless it is empty. Goes to the list of applications when it is sent, or shows that it failed. */
  const sendInformationRequest = (event: FormEvent) => {
    event.preventDefault();
    if (!note.trim()) {
      setProblem("empty");
      return;
    }
    setProblem(null);
    setIsSending(true);
    requestInformation(stateCode, application.id, note)
      .then((updatedApplication) => {
        // The API gives the day to answer by on every application that waits on its PA.
        storeReviewNoticeForApplicationList({
          kind: "requested",
          name,
          answerBy: String(updatedApplication.resubmit_by),
        });
        router.push("/applications");
      })
      .catch(() => {
        setProblem("failed");
        setIsSending(false);
      });
  };

  return (
    <CaseSection heading={t("request.heading")}>
      {problem === "empty" && (
        <ErrorSummary
          heading={t("request.errorHeading")}
          items={[
            { id: REQUEST_NOTE_INPUT_ID, message: t("request.noteRequired") },
          ]}
        />
      )}
      {problem === "failed" && (
        <AlertBanner type="error" heading={t("errorHeading")}>
          {t("request.sendFailed")}
        </AlertBanner>
      )}
      <p className="text-base">{t("request.requiredNote")}</p>
      <Form onSubmit={sendInformationRequest} large noValidate>
        <Label htmlFor={REQUEST_NOTE_INPUT_ID} requiredMarker>
          {t("request.label", { name })}
        </Label>
        <div className="usa-hint" id={`${REQUEST_NOTE_INPUT_ID}Hint`}>
          {t("request.hint", {
            name,
            date: formatDate(application.answer_by_if_asked),
          })}
        </div>
        <Textarea
          id={REQUEST_NOTE_INPUT_ID}
          name={REQUEST_NOTE_INPUT_ID}
          aria-describedby={`${REQUEST_NOTE_INPUT_ID}Hint`}
          maxLength={MAX_NOTE_LENGTH}
          required
          error={problem === "empty"}
          value={note}
          onChange={(event) => setNote(event.target.value)}
        />
        <Button type="submit" disabled={isSending}>
          {t("request.send")}
        </Button>
        <p>
          <Link className="usa-link" href={applicationCaseHref(application.id)}>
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
