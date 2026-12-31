import {
  Button,
  Checkbox,
  Fieldset,
  Form,
  type ModalRef,
  Radio,
} from "@trussworks/react-uswds";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { FormEvent, useEffect, useRef, useState } from "react";
import { FormProvider, useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";

import AlertBanner from "src/components/AlertBanner";
import { CaseSection } from "src/components/CaseLayout";
import ConfirmModal from "src/components/ConfirmModal";
import { DateFields } from "src/components/DateFields";
import ErrorSummary from "src/components/ErrorSummary";
import {
  FilePickerField,
  type UploadedDocument,
} from "src/components/FilePickerField";
import { SelectField } from "src/components/SelectField";
import { ApiError } from "src/lib/apiError";
import {
  type ApplicationCase,
  type Decision,
  recordDecision,
  informationRequestHref,
} from "src/lib/applicationReview";
import { isRealDate } from "src/lib/dates";
import { storeReviewNoticeForApplicationList } from "src/lib/reviewNotice";

// The IDs of the form's inputs. An ID is also the name of the field in `react-hook-form`.
const BACKGROUND_CHECK_DATE_INPUT_ID = "backgroundCheckDate";
const CHECKED_REQUIREMENTS_INPUT_ID = "checkedRequirements";
const DENIAL_REASON_INPUT_ID = "denialReason";
const DECISION_DOCUMENT_INPUT_ID = "decisionDocument";

/** What the form holds through `react-hook-form`: the two fields whose components store their own value there. */
interface ReviewFormValues {
  [BACKGROUND_CHECK_DATE_INPUT_ID]: string | null;
  [DECISION_DOCUMENT_INPUT_ID]?: UploadedDocument;
}

/** Each thing that can be missing, or must be fixed, when the reviewer tries to record a decision. */
type ReviewFormProblem =
  "date" | "dateNotReal" | "checked" | "decision" | "reason";

/** The error codes the API refuses a decision with that the form has its own message for. */
const REFUSAL_CODES_WITH_OWN_MESSAGE = [
  "LICENSE_NOT_ON_RECORD",
  "LINKED_TO_ANOTHER_PA",
  "INVALID_TRANSITION",
  "DOCUMENT_NOT_CLEAN",
] as const;
type RefusalMessageKey =
  (typeof REFUSAL_CODES_WITH_OWN_MESSAGE)[number] | "futureDate" | "other";

/** Returns the key of the message that says why the API refused the decision, given the `error` the call raised. */
function refusalMessageKeyForError(error: unknown): RefusalMessageKey {
  if (!(error instanceof ApiError)) return "other";
  const codeWithOwnMessage = REFUSAL_CODES_WITH_OWN_MESSAGE.find(
    (code) => code === error.code,
  );
  if (codeWithOwnMessage) return codeWithOwnMessage;
  const aboutTheDate = error.details?.some((detail) =>
    detail.includes("background_check_completed_on"),
  );
  return aboutTheDate ? "futureDate" : "other";
}

/** The ID of the input an error summary link moves to for each problem. */
const INPUT_ID_FOR_PROBLEM: Record<ReviewFormProblem, string> = {
  date: `${BACKGROUND_CHECK_DATE_INPUT_ID}Month`,
  dateNotReal: `${BACKGROUND_CHECK_DATE_INPUT_ID}Month`,
  checked: CHECKED_REQUIREMENTS_INPUT_ID,
  decision: "decision-not_eligible",
  reason: DENIAL_REASON_INPUT_ID,
};

/** The files the reviewer uploaded as proof, each with a button to leave it out, and a picker to add another. */
function DecisionDocuments({
  stateCode,
  documents,
  onRemove,
  pickerKey,
}: {
  stateCode: string;
  documents: UploadedDocument[];
  onRemove: (document: UploadedDocument) => void;
  pickerKey: number;
}) {
  const { t } = useTranslation("review");
  return (
    <>
      <FilePickerField
        // A new key gives an empty picker once a file is uploaded, ready for the next one. Removing
        // a file from the list keeps the key, so a file still uploading is not lost.
        key={pickerKey}
        id={DECISION_DOCUMENT_INPUT_ID}
        label={t("review.documents.label")}
        hint={t("review.documents.hint")}
        kind="eligibility_verification"
        target={{ kind: "state", stateCode }}
        optional
      />
      {documents.length > 0 && (
        <ul className="usa-list usa-list--unstyled margin-top-1">
          {documents.map((document) => (
            <li key={document.id}>
              {document.fileName}{" "}
              <Button type="button" unstyled onClick={() => onRemove(document)}>
                {t("review.documents.remove", { fileName: document.fileName })}
              </Button>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

/** A group of inputs with its message above them when something in it must be fixed. */
function FieldGroup({
  legend,
  error,
  children,
}: {
  legend: React.ReactNode;
  error?: string;
  children: React.ReactNode;
}) {
  return (
    <div
      className={
        error ? "usa-form-group usa-form-group--error" : "usa-form-group"
      }
    >
      <Fieldset legend={legend} legendStyle="default">
        {error && <span className="usa-error-message">{error}</span>}
        {children}
      </Fieldset>
    </div>
  );
}

/** The asterisk beside the label of a field that must be filled in. */
function RequiredMark() {
  const { t } = useTranslation("review");
  return (
    <abbr
      title={t("request.requiredMarkTitle")}
      className="usa-hint usa-hint--required"
    >
      *
    </abbr>
  );
}

export interface ReviewFormProps {
  application: ApplicationCase;
  stateCode: string;
  stateName: string;
}

/** Where a reviewer records their decision on an application. They confirm in a dialog before it is sent. */
export default function ReviewForm({
  application,
  stateCode,
  stateName,
}: ReviewFormProps) {
  const { t } = useTranslation("review");
  const router = useRouter();
  const form = useForm<ReviewFormValues>({
    defaultValues: { [BACKGROUND_CHECK_DATE_INPUT_ID]: null },
  });
  const modalRef = useRef<ModalRef>(null);
  const [hasCheckedRequirements, setHasCheckedRequirements] = useState(false);
  const [decision, setDecision] = useState<Decision | null>(null);
  const [reason, setReason] = useState("");
  const [documents, setDocuments] = useState<UploadedDocument[]>([]);
  const [problemsFound, setProblemsFound] = useState<ReviewFormProblem[]>([]);
  const [refusal, setRefusal] = useState<RefusalMessageKey | null>(null);
  const [isRecording, setIsRecording] = useState(false);
  const [uploadCount, setUploadCount] = useState(0);
  const { name } = application;
  const documentJustUploaded = form.watch(DECISION_DOCUMENT_INPUT_ID);

  useEffect(() => {
    // The picker holds one file. Once it has uploaded one, the file joins the list and the
    // picker is emptied, so the reviewer can add another.
    if (!documentJustUploaded) return;
    setDocuments((kept) => [...kept, documentJustUploaded]);
    setUploadCount((count) => count + 1);
    form.setValue(DECISION_DOCUMENT_INPUT_ID, undefined);
  }, [documentJustUploaded, form]);

  /** Shows what is missing, or opens the dialog that asks the reviewer to confirm when nothing is. */
  const askToConfirm = (event: FormEvent) => {
    event.preventDefault();
    const problemsStillFound: ReviewFormProblem[] = [];
    const date = form.getValues(BACKGROUND_CHECK_DATE_INPUT_ID);
    if (!date) problemsStillFound.push("date");
    else if (!isRealDate(date)) problemsStillFound.push("dateNotReal");
    if (!hasCheckedRequirements) problemsStillFound.push("checked");
    if (!decision) problemsStillFound.push("decision");
    if (decision === "not_eligible" && !reason)
      problemsStillFound.push("reason");
    setProblemsFound(problemsStillFound);
    setRefusal(null);
    if (problemsStillFound.length === 0)
      modalRef.current?.toggleModal(undefined, true);
  };

  /** Sends the decision to the API. Goes to the list of applications when it is recorded, or shows why it was refused. */
  const sendDecision = () => {
    // The dialog opens only once a date and a decision are given.
    const isEligible = decision === "eligible";
    setIsRecording(true);
    recordDecision(stateCode, application.id, {
      decision: decision as Decision,
      background_check_completed_on: String(
        form.getValues(BACKGROUND_CHECK_DATE_INPUT_ID),
      ),
      checked_license_and_requirements: true,
      denial_reason_code: isEligible ? null : reason,
      document_ids: documents.map((document) => document.id),
    })
      .then(() => {
        storeReviewNoticeForApplicationList({
          kind: isEligible ? "eligible" : "notEligible",
          name,
          practitionerId: application.practitioner_id,
          stateName,
        });
        router.push("/applications");
      })
      .catch((error: unknown) => {
        setRefusal(refusalMessageKeyForError(error));
        setIsRecording(false);
      });
  };

  /** Returns the message shown beside the input for `item`, or undefined when that problem was not found. */
  const inlineMessageForProblem = (item: ReviewFormProblem) =>
    problemsFound.includes(item)
      ? t(`review.missing.${item}.inline`)
      : undefined;

  return (
    <CaseSection heading={t("review.heading")}>
      {problemsFound.length > 0 && (
        <ErrorSummary
          heading={t("review.missing.heading")}
          items={problemsFound.map((item) => ({
            id: INPUT_ID_FOR_PROBLEM[item],
            message: t(`review.missing.${item}.summary`),
          }))}
        />
      )}
      {refusal && (
        <AlertBanner type="error" heading={t("review.refused.heading")}>
          {t(`review.refused.${refusal}`)}
        </AlertBanner>
      )}
      <p>{t("review.intro")}</p>
      <p className="text-base">{t("request.requiredNote")}</p>
      <FormProvider {...form}>
        <Form onSubmit={askToConfirm} large noValidate>
          <h3>{t("review.backgroundCheck.heading")}</h3>
          <FieldGroup
            error={
              inlineMessageForProblem("date") ??
              inlineMessageForProblem("dateNotReal")
            }
            legend={
              <>
                {t("review.backgroundCheck.label")} <RequiredMark />
                <span className="usa-hint display-block">
                  {t("review.backgroundCheck.hint")}
                </span>
              </>
            }
          >
            <DateFields
              id={BACKGROUND_CHECK_DATE_INPUT_ID}
              name=""
              error={
                problemsFound.includes("date") ||
                problemsFound.includes("dateNotReal")
              }
            />
          </FieldGroup>
          <FieldGroup legend={null} error={inlineMessageForProblem("checked")}>
            <Checkbox
              id={CHECKED_REQUIREMENTS_INPUT_ID}
              name={CHECKED_REQUIREMENTS_INPUT_ID}
              label={
                <>
                  {t("review.checked")} <RequiredMark />
                </>
              }
              checked={hasCheckedRequirements}
              onChange={(event) =>
                setHasCheckedRequirements(event.target.checked)
              }
            />
          </FieldGroup>
          <FieldGroup
            error={inlineMessageForProblem("decision")}
            legend={
              <>
                {t("review.decision.label")} <RequiredMark />
              </>
            }
          >
            <Radio
              id="decision-eligible"
              name="decision"
              label={t("review.decision.eligible")}
              labelDescription={
                application.may_find_eligible
                  ? undefined
                  : t("review.decision.noLicense", { state: stateName })
              }
              disabled={!application.may_find_eligible}
              checked={decision === "eligible"}
              onChange={() => setDecision("eligible")}
            />
            <Radio
              id="decision-not_eligible"
              name="decision"
              label={t("review.decision.notEligible")}
              checked={decision === "not_eligible"}
              onChange={() => setDecision("not_eligible")}
            />
          </FieldGroup>
          {decision === "not_eligible" && (
            <SelectField
              id={DENIAL_REASON_INPUT_ID}
              label={t("review.reason.label")}
              placeholder={t("review.reason.placeholder")}
              required
              options={application.denial_reasons.map((denialReason) => [
                denialReason.code,
                denialReason.label,
              ])}
              defaultValue={reason}
              onChange={(event) =>
                setReason((event.target as HTMLSelectElement).value)
              }
              error={inlineMessageForProblem("reason")}
            />
          )}
          <DecisionDocuments
            stateCode={stateCode}
            documents={documents}
            pickerKey={uploadCount}
            onRemove={(removed) =>
              setDocuments((kept) =>
                kept.filter((document) => document !== removed),
              )
            }
          />
          <Button type="submit" disabled={isRecording}>
            {t("review.record")}
          </Button>
          <p>
            <Link
              className="usa-link"
              href={informationRequestHref(application.id)}
            >
              {t("case.askForMore", { name })}
            </Link>
          </p>
        </Form>
      </FormProvider>
      <ConfirmModal
        id="confirm-decision"
        modalRef={modalRef}
        heading={t("review.confirm.heading")}
        confirmLabel={t("review.record")}
        onConfirm={sendDecision}
      >
        {decision === "eligible"
          ? t("review.confirm.eligible", { name, state: stateName })
          : t("review.confirm.notEligible", { name, state: stateName })}
      </ConfirmModal>
    </CaseSection>
  );
}
