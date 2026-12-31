"use client";

import { Button, Checkbox, Fieldset, Form } from "@trussworks/react-uswds";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { FormEvent, ReactNode, useEffect, useState } from "react";
import { FormProvider, UseFormReturn, useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";

import AlertBanner from "src/components/AlertBanner";
import ErrorSummary from "src/components/ErrorSummary";
import PageHeading from "src/components/PageHeading";
import ProtectedRoute from "src/components/ProtectedRoute";
import StepIndicator from "src/components/StepIndicator";
import { TextField } from "src/components/TextField";
import {
  Application,
  Attestation,
  acceptAttestation,
  hasAcceptedAttestation,
  loadApplications,
  loadAttestations,
  loadStates,
  findEditableApplication,
  nameOfState,
  submitApplication,
} from "src/lib/application";
import { ApiError } from "src/lib/apiError";

// The codes of the two attestations the page shows apart from the others, each under its own heading.
const BACKGROUND_CHECK_CODE = "background_check";
const SWORN_STATEMENT_CODE = "truthfulness";

/** Whether each attestation's checkbox is ticked, by attestation code, and the name typed in `swornName`. */
type StatementsFormValues = Record<string, boolean | string>;
type ErrorKey =
  | "save"
  | "stateNotLive"
  | "statementsChanged"
  | "documentStillScanning"
  | "documentNotClean";
/** An answer the PA must give before submitting. `statements` stands for every checkbox in the first group. */
type MissingAnswer = "statements" | "backgroundCheck" | "sworn" | "swornName";

/** For each missing answer, the key in `src/i18n/en/application.json` of the message that says what to fix. */
const FIX_MESSAGE_KEYS = {
  statements: "fix.statements",
  backgroundCheck: "fix.understand",
  sworn: "fix.statement",
  swornName: "fix.swornName",
} as const;

interface AttestationCheckboxProps {
  attestation: Attestation;
  form: UseFormReturn<StatementsFormValues>;
  /** Shown in place of the attestation's own text. */
  label?: string;
}

function AttestationCheckbox({
  attestation,
  form,
  label,
}: AttestationCheckboxProps) {
  const { ref, name, onChange, onBlur } = form.register(attestation.code);
  return (
    <Checkbox
      id={`statement-${attestation.code}`}
      label={label ?? attestation.text}
      inputRef={ref}
      name={name}
      onChange={onChange}
      onBlur={onBlur}
    />
  );
}

/**
 * Wraps one or more checkboxes. When `error` says what to fix, the checkboxes are drawn as a group
 * in error, with the message above them and `legend` as the group's label.
 */
function CheckboxGroup({
  id,
  error,
  legend,
  children,
}: {
  id: string;
  error?: string;
  legend?: string;
  children: ReactNode;
}) {
  if (!error) return children;
  return (
    <div className="usa-form-group usa-form-group--error">
      <Fieldset
        legend={legend}
        legendStyle="default"
        aria-describedby={`${id}Error`}
      >
        <span className="usa-error-message" id={`${id}Error`}>
          {error}
        </span>
        {children}
      </Fieldset>
    </div>
  );
}

interface StatementsFormProps {
  application: Application;
  attestations: Attestation[];
  stateName: string;
  /** Called when the API reports that the attestations changed after the page loaded them. */
  onAttestationsChanged: () => void;
}

/** The form for step 2 of the application, or of resubmitting it: a checkbox for each attestation, then the background check, the sworn statement, and the PA's name. */
function StatementsForm({
  application,
  attestations,
  stateName,
  onAttestationsChanged,
}: StatementsFormProps) {
  const { t } = useTranslation("application");
  const router = useRouter();
  const form = useForm<StatementsFormValues>({
    defaultValues: {
      ...Object.fromEntries(
        attestations.map((attestation) => [
          attestation.code,
          hasAcceptedAttestation(application, attestation),
        ]),
      ),
      swornName: "",
    },
  });
  const [errorKey, setErrorKey] = useState<ErrorKey | null>(null);
  const statements = attestations.filter(
    (attestation) =>
      attestation.code !== BACKGROUND_CHECK_CODE &&
      attestation.code !== SWORN_STATEMENT_CODE,
  );
  const backgroundCheck = attestations.find(
    (attestation) => attestation.code === BACKGROUND_CHECK_CODE,
  );
  const swornStatement = attestations.find(
    (attestation) => attestation.code === SWORN_STATEMENT_CODE,
  );
  const resubmitting = application.status === "info_requested";
  const [missingAnswers, setMissingAnswers] = useState<MissingAnswer[]>([]);

  async function acceptAndSubmit(values: StatementsFormValues) {
    setErrorKey(null);
    try {
      await Promise.all(
        attestations
          .filter(
            (attestation) => !hasAcceptedAttestation(application, attestation),
          )
          .map((attestation) =>
            acceptAttestation(
              application.id,
              attestation.code,
              attestation.version,
            ),
          ),
      );
      // The first step shows the PA's reply document as uploaded only when its scan found it
      // clean, so that is the only one sent. One that failed to upload, or that the scan
      // refused, must not stop the PA resubmitting.
      const reply = application.response_document;
      await submitApplication(
        application.id,
        String(values.swornName),
        reply?.scan_status === "clean" ? [reply.id] : [],
      );
      router.push("/application/received");
    } catch (error) {
      const code = error instanceof ApiError ? error.code : null;
      if (code === "ATTESTATIONS_OUT_OF_DATE") {
        setErrorKey("statementsChanged");
        onAttestationsChanged();
      } else {
        const errorKeyByCode: Record<string, ErrorKey> = {
          STATE_NOT_LIVE: "stateNotLive",
          DOCUMENT_SCAN_NOT_FINISHED: "documentStillScanning",
          DOCUMENT_NOT_CLEAN: "documentNotClean",
        };
        setErrorKey(errorKeyByCode[String(code)] ?? "save");
      }
    }
  }

  const fixMessage = (answer: MissingAnswer) =>
    missingAnswers.includes(answer) ? t(FIX_MESSAGE_KEYS[answer]) : undefined;
  // The input the error summary's link moves to for each missing answer. For a group of
  // checkboxes it is the first one.
  const inputIdByMissingAnswer: Record<MissingAnswer, string> = {
    statements: `statement-${statements[0].code}`,
    backgroundCheck: `statement-${BACKGROUND_CHECK_CODE}`,
    sworn: `statement-${SWORN_STATEMENT_CODE}`,
    swornName: "swornName",
  };

  const validateThenSubmit = (event: FormEvent) => {
    event.preventDefault();
    const values = form.getValues();
    // An attestation the API did not list has no checkbox, so it counts as ticked.
    const isTicked = (attestation?: Attestation) =>
      !attestation || values[attestation.code] === true;
    const stillMissing: MissingAnswer[] = [];
    if (!statements.every(isTicked)) stillMissing.push("statements");
    if (!isTicked(backgroundCheck)) stillMissing.push("backgroundCheck");
    if (!isTicked(swornStatement)) stillMissing.push("sworn");
    if (!String(values.swornName).trim()) stillMissing.push("swornName");
    setMissingAnswers(stillMissing);
    if (stillMissing.length === 0) void acceptAndSubmit(values);
  };

  return (
    <FormProvider {...form}>
      <Form onSubmit={validateThenSubmit} large noValidate>
        <PageHeading title={t("statements.title")} />
        {missingAnswers.length > 0 && (
          <ErrorSummary
            heading={t("fix.submit")}
            items={missingAnswers.map((answer) => ({
              id: inputIdByMissingAnswer[answer],
              message: t(FIX_MESSAGE_KEYS[answer]),
            }))}
          />
        )}
        {resubmitting && <p>{t("statements.resubmitIntro")}</p>}
        {errorKey && (
          <AlertBanner type="error" heading={t("errors.heading")}>
            {t(`errors.${errorKey}`)}
          </AlertBanner>
        )}
        <p className="text-base">{t("required")}</p>
        <h2>{t("statements.heading")}</h2>
        <CheckboxGroup
          id="statements"
          legend={`${t("fix.statementsGroup")} *`}
          error={fixMessage("statements")}
        >
          {statements.map((attestation) => (
            <AttestationCheckbox
              key={attestation.code}
              attestation={attestation}
              form={form}
            />
          ))}
        </CheckboxGroup>
        {backgroundCheck && (
          <>
            <h2>{t("statements.backgroundHeading")}</h2>
            <p>{t("statements.backgroundCheck", { state: stateName })}</p>
            <CheckboxGroup
              id="backgroundCheck"
              error={fixMessage("backgroundCheck")}
            >
              <AttestationCheckbox
                attestation={backgroundCheck}
                form={form}
                label={t("statements.understand")}
              />
            </CheckboxGroup>
          </>
        )}
        {swornStatement && (
          <>
            <h2>{t("statements.swornHeading")}</h2>
            <CheckboxGroup id="sworn" error={fixMessage("sworn")}>
              <AttestationCheckbox attestation={swornStatement} form={form} />
            </CheckboxGroup>
          </>
        )}
        <TextField
          id="swornName"
          label={t("statements.swornName")}
          error={fixMessage("swornName")}
        />
        <div className="margin-top-4 display-flex flex-align-center">
          <Button type="submit" className="margin-top-0">
            {t(resubmitting ? "statements.resubmit" : "statements.submit")}
          </Button>
          <Link href="/application" className="usa-link margin-left-3">
            {t("statements.back")}
          </Link>
        </div>
      </Form>
    </FormProvider>
  );
}

interface StatementsPageData {
  application: Application;
  attestations: Attestation[];
  stateName: string;
}

/** Loads the PA's application and the attestations, then shows the form. A PA with no application to work on is sent back to step 1. */
function StatementsPage() {
  const { t } = useTranslation("application");
  const router = useRouter();
  const [loaded, setLoaded] = useState<StatementsPageData | null>(null);
  // Raised to load the page again, with a fresh form, after the attestations changed.
  const [reloadCount, setReloadCount] = useState(0);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let isLatestRequest = true;
    Promise.all([loadApplications(), loadAttestations(), loadStates()])
      .then(([applications, attestations, states]) => {
        const application = findEditableApplication(applications);
        if (!application) {
          router.replace("/application");
          return;
        }
        const stateName = nameOfState(
          states,
          application.qualifying_license_state_code,
        );
        if (isLatestRequest)
          setLoaded({ application, attestations, stateName });
      })
      .catch(() => {
        if (isLatestRequest) setFailed(true);
      });
    return () => {
      isLatestRequest = false;
    };
  }, [router, reloadCount]);

  return (
    <div className="usa-section">
      <div className="grid-container">
        <div className="grid-row">
          <div className="grid-col-12 desktop:grid-col-8">
            <StepIndicator
              steps={[t("steps.license"), t("steps.statements")]}
              current={1}
            />
            {failed && (
              <AlertBanner type="error" heading={t("errors.heading")}>
                {t("errors.load")}
              </AlertBanner>
            )}
            {loaded && (
              <StatementsForm
                key={reloadCount}
                application={loaded.application}
                attestations={loaded.attestations}
                stateName={loaded.stateName}
                onAttestationsChanged={() =>
                  setReloadCount((count) => count + 1)
                }
              />
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

/** The second step of the participation application: statements and submit. */
export default function Page() {
  return (
    <ProtectedRoute>
      <StatementsPage />
    </ProtectedRoute>
  );
}
