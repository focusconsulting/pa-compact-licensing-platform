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
  requestHref,
} from "src/lib/applicationReview";
import { isRealDate } from "src/lib/dates";
import { leaveReviewNotice } from "src/lib/reviewNotice";

const DATE_ID = "backgroundCheckDate";
const CHECKED_ID = "checkedRequirements";
const REASON_ID = "denialReason";
const DOCUMENT_ID = "decisionDocument";

/** What the form holds through `react-hook-form`: the two fields whose components store their own value there. */
interface Values {
  [DATE_ID]: string | null;
  [DOCUMENT_ID]?: UploadedDocument;
}

/** What is still missing, or must be fixed, when the reviewer tries to record a decision. */
type Missing = "date" | "dateNotReal" | "checked" | "decision" | "reason";

/** The refusals the API gives a decision that the form has words for. */
const KNOWN_REFUSALS = [
  "LICENSE_NOT_ON_RECORD",
  "LINKED_TO_ANOTHER_PA",
  "INVALID_TRANSITION",
  "DOCUMENT_NOT_CLEAN",
] as const;
type Refusal = (typeof KNOWN_REFUSALS)[number] | "futureDate" | "other";

/** Which message says why the API refused the decision. */
function refusalFrom(error: unknown): Refusal {
  if (!(error instanceof ApiError)) return "other";
  const known = KNOWN_REFUSALS.find((code) => code === error.code);
  if (known) return known;
  const aboutTheDate = error.details?.some((detail) =>
    detail.includes("background_check_completed_on"),
  );
  return aboutTheDate ? "futureDate" : "other";
}

/** The input an error summary link moves to for each missing item. */
const INPUT_FOR: Record<Missing, string> = {
  date: `${DATE_ID}Month`,
  dateNotReal: `${DATE_ID}Month`,
  checked: CHECKED_ID,
  decision: "decision-not_eligible",
  reason: REASON_ID,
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
        id={DOCUMENT_ID}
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

const REQUIRED_MARK = (
  <abbr title="required" className="usa-hint usa-hint--required">
    *
  </abbr>
);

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
  const form = useForm<Values>({ defaultValues: { [DATE_ID]: null } });
  const modalRef = useRef<ModalRef>(null);
  const [checked, setChecked] = useState(false);
  const [decision, setDecision] = useState<Decision | null>(null);
  const [reason, setReason] = useState("");
  const [documents, setDocuments] = useState<UploadedDocument[]>([]);
  const [missing, setMissing] = useState<Missing[]>([]);
  const [refusal, setRefusal] = useState<Refusal | null>(null);
  const [isRecording, setIsRecording] = useState(false);
  const [uploadCount, setUploadCount] = useState(0);
  const { name } = application;
  const uploaded = form.watch(DOCUMENT_ID);

  useEffect(() => {
    // The picker holds one file. Once it has uploaded one, the file joins the list and the
    // picker is emptied, so the reviewer can add another.
    if (!uploaded) return;
    setDocuments((kept) => [...kept, uploaded]);
    setUploadCount((count) => count + 1);
    form.setValue(DOCUMENT_ID, undefined);
  }, [uploaded, form]);

  const askToConfirm = (event: FormEvent) => {
    event.preventDefault();
    const stillMissing: Missing[] = [];
    const date = form.getValues(DATE_ID);
    if (!date) stillMissing.push("date");
    else if (!isRealDate(date)) stillMissing.push("dateNotReal");
    if (!checked) stillMissing.push("checked");
    if (!decision) stillMissing.push("decision");
    if (decision === "not_eligible" && !reason) stillMissing.push("reason");
    setMissing(stillMissing);
    setRefusal(null);
    if (stillMissing.length === 0)
      modalRef.current?.toggleModal(undefined, true);
  };

  const record = () => {
    // The dialog opens only once a date and a decision are given.
    const isEligible = decision === "eligible";
    setIsRecording(true);
    recordDecision(stateCode, application.id, {
      decision: decision as Decision,
      background_check_completed_on: String(form.getValues(DATE_ID)),
      checked_license_and_requirements: true,
      denial_reason_code: isEligible ? null : reason,
      document_ids: documents.map((document) => document.id),
    })
      .then(() => {
        leaveReviewNotice({
          kind: isEligible ? "eligible" : "notEligible",
          name,
          practitionerId: application.practitioner_id,
          stateName,
        });
        router.push("/applications");
      })
      .catch((error: unknown) => {
        setRefusal(refusalFrom(error));
        setIsRecording(false);
      });
  };

  const fix = (item: Missing) =>
    missing.includes(item) ? t(`review.missing.${item}.inline`) : undefined;

  return (
    <CaseSection heading={t("review.heading")}>
      {missing.length > 0 && (
        <ErrorSummary
          heading={t("review.missing.heading")}
          items={missing.map((item) => ({
            id: INPUT_FOR[item],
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
            error={fix("date") ?? fix("dateNotReal")}
            legend={
              <>
                {t("review.backgroundCheck.label")} {REQUIRED_MARK}
                <span className="usa-hint display-block">
                  {t("review.backgroundCheck.hint")}
                </span>
              </>
            }
          >
            <DateFields
              id={DATE_ID}
              name=""
              error={
                missing.includes("date") || missing.includes("dateNotReal")
              }
            />
          </FieldGroup>
          <FieldGroup legend={null} error={fix("checked")}>
            <Checkbox
              id={CHECKED_ID}
              name={CHECKED_ID}
              label={
                <>
                  {t("review.checked")} {REQUIRED_MARK}
                </>
              }
              checked={checked}
              onChange={(event) => setChecked(event.target.checked)}
            />
          </FieldGroup>
          <FieldGroup
            error={fix("decision")}
            legend={
              <>
                {t("review.decision.label")} {REQUIRED_MARK}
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
              id={REASON_ID}
              label={t("review.reason.label")}
              placeholder={t("review.reason.placeholder")}
              required
              options={application.denial_reasons.map((each) => [
                each.code,
                each.label,
              ])}
              defaultValue={reason}
              onChange={(event) =>
                setReason((event.target as HTMLSelectElement).value)
              }
              error={fix("reason")}
            />
          )}
          <DecisionDocuments
            stateCode={stateCode}
            documents={documents}
            pickerKey={uploadCount}
            onRemove={(removed) =>
              setDocuments((kept) => kept.filter((each) => each !== removed))
            }
          />
          <Button type="submit" disabled={isRecording}>
            {t("review.record")}
          </Button>
          <p>
            <Link className="usa-link" href={requestHref(application.id)}>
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
        onConfirm={record}
      >
        {decision === "eligible"
          ? t("review.confirm.eligible", { name, state: stateName })
          : t("review.confirm.notEligible", { name, state: stateName })}
      </ConfirmModal>
    </CaseSection>
  );
}
