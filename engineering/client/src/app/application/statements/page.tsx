"use client";

import { Button, Checkbox, Form } from "@trussworks/react-uswds";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { FormProvider, UseFormReturn, useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";

import AlertBanner from "src/components/AlertBanner";
import PageHeading from "src/components/PageHeading";
import ProtectedRoute from "src/components/ProtectedRoute";
import StepIndicator from "src/components/StepIndicator";
import { TextField } from "src/components/TextField";
import {
  Application,
  ApplicationError,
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

// The codes of the two attestations the page shows apart from the others, each under its own heading.
const BACKGROUND_CHECK_CODE = "background_check";
const SWORN_STATEMENT_CODE = "truthfulness";

/** Whether each attestation's checkbox is ticked, by attestation code, and the name typed in `swornName`. */
type StatementsFormValues = Record<string, boolean | string>;
type ErrorKey = "save" | "stateNotLive" | "statementsChanged";

interface AttestationCheckboxProps {
  attestation: Attestation;
  form: UseFormReturn<StatementsFormValues>;
  /** Shown in place of the attestation's own text. */
  label?: string;
}

/** One required checkbox that accepts an attestation. */
function AttestationCheckbox({
  attestation,
  form,
  label,
}: AttestationCheckboxProps) {
  const { ref, name, onChange, onBlur } = form.register(attestation.code, {
    required: true,
  });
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

interface StatementsFormProps {
  application: Application;
  attestations: Attestation[];
  stateName: string;
  /** Called when the API reports that the attestations changed after the page loaded them. */
  onAttestationsChanged: () => void;
}

/** The form for step 2 of the application: a checkbox for each attestation, then the background check, the sworn statement, and the PA's name. */
function StatementsForm({
  application,
  attestations,
  stateName,
  onAttestationsChanged,
}: StatementsFormProps) {
  const { t } = useTranslation("application");
  const router = useRouter();
  const form = useForm<StatementsFormValues>({
    defaultValues: Object.fromEntries(
      attestations.map((attestation) => [
        attestation.code,
        hasAcceptedAttestation(application, attestation),
      ]),
    ),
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
      await submitApplication(application.id, String(values.swornName));
      router.push("/application/received");
    } catch (error) {
      const code = error instanceof ApplicationError ? error.code : null;
      if (code === "ATTESTATIONS_OUT_OF_DATE") {
        setErrorKey("statementsChanged");
        onAttestationsChanged();
      } else {
        setErrorKey(code === "STATE_NOT_LIVE" ? "stateNotLive" : "save");
      }
    }
  }

  return (
    <FormProvider {...form}>
      <Form onSubmit={form.handleSubmit(acceptAndSubmit)} large>
        <PageHeading title={t("statements.title")} />
        {errorKey && (
          <AlertBanner type="error" heading={t("errors.heading")}>
            {t(`errors.${errorKey}`)}
          </AlertBanner>
        )}
        <p className="text-base">{t("required")}</p>
        <h2>{t("statements.heading")}</h2>
        {statements.map((attestation) => (
          <AttestationCheckbox
            key={attestation.code}
            attestation={attestation}
            form={form}
          />
        ))}
        {backgroundCheck && (
          <>
            <h2>{t("statements.backgroundHeading")}</h2>
            <p>{t("statements.backgroundCheck", { state: stateName })}</p>
            <AttestationCheckbox
              attestation={backgroundCheck}
              form={form}
              label={t("statements.understand")}
            />
          </>
        )}
        {swornStatement && (
          <>
            <h2>{t("statements.swornHeading")}</h2>
            <AttestationCheckbox attestation={swornStatement} form={form} />
          </>
        )}
        <TextField id="swornName" label={t("statements.swornName")} />
        <div className="margin-top-4 display-flex flex-align-center">
          <Button type="submit" className="margin-top-0">
            {t("statements.submit")}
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
        const stateName = nameOfState(states, application.sql_state_code);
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
