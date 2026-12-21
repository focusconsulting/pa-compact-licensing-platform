"use client";

import { Button, Checkbox, Fieldset, Form } from "@trussworks/react-uswds";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { FormEvent, useEffect, useState } from "react";
import { FormProvider, UseFormReturn, useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";

import PrivilegePage from "src/app/privileges/PrivilegePage";
import AlertBanner from "src/components/AlertBanner";
import ErrorSummary from "src/components/ErrorSummary";
import PageHeading from "src/components/PageHeading";
import ProtectedRoute from "src/components/ProtectedRoute";
import { TextField } from "src/components/TextField";
import { Attestation } from "src/lib/application";
import { ApiError } from "src/lib/apiError";
import {
  JURISPRUDENCE_ATTESTATION_CODE,
  PrivilegeSelection,
  StateChoice,
  applyForPrivileges,
  clearSelection,
  listStateNames,
  loadPrivilegeAttestations,
  loadPrivilegeOptions,
  readSelection,
} from "src/lib/privileges";

/** Whether each checkbox is ticked, by its ID, and the name typed in `swornName`. */
type AttestationsFormValues = Record<string, boolean | string>;
type ErrorKey =
  | "save"
  | "statementsChanged"
  | "stateNotAvailable"
  | "documentNotClean"
  | "notEligible";

const ERROR_KEY_BY_CODE: Record<string, ErrorKey> = {
  STATE_NOT_AVAILABLE: "stateNotAvailable",
  DOCUMENT_NOT_CLEAN: "documentNotClean",
  NOT_ELIGIBLE_FOR_PRIVILEGES: "notEligible",
};

const attestationId = (code: string) => `attestation-${code}`;
const jurisprudenceId = (stateCode: string) => `jurisprudence-${stateCode}`;

/** Something the PA must fix before continuing, with the input the error summary's link moves to. */
interface Problem {
  id: string;
  message: string;
}

function FormCheckbox({
  id,
  label,
  form,
}: {
  id: string;
  label: string;
  form: UseFormReturn<AttestationsFormValues>;
}) {
  const { ref, name, onChange, onBlur } = form.register(id);
  return (
    <Checkbox
      id={id}
      label={`${label} *`}
      inputRef={ref}
      name={name}
      onChange={onChange}
      onBlur={onBlur}
    />
  );
}

interface AttestationsFormProps {
  chosen: StateChoice[];
  selection: PrivilegeSelection;
  attestations: Attestation[];
  /** True when the attestations changed after the page first loaded them. The form then shows a notice. */
  reloadedAfterChange: boolean;
  /** True when a state the PA chose is no longer one they can apply to. The form then shows a notice. */
  lostAChosenState: boolean;
  /** Called when the API reports that the attestations changed after the page loaded them. */
  onAttestationsChanged: () => void;
}

/** Step 2: the attestations every state asks for, a jurisprudence confirmation for each state that asks for one, and the sworn statement. Continuing applies. */
function AttestationsForm({
  chosen,
  selection,
  attestations,
  reloadedAfterChange,
  lostAChosenState,
  onAttestationsChanged,
}: AttestationsFormProps) {
  const { t } = useTranslation("privileges");
  const router = useRouter();
  const form = useForm<AttestationsFormValues>({
    defaultValues: { swornName: "" },
  });
  const [problems, setProblems] = useState<Problem[]>([]);
  const [errorKey, setErrorKey] = useState<ErrorKey | null>(() => {
    if (reloadedAfterChange) return "statementsChanged";
    return lostAChosenState ? "stateNotAvailable" : null;
  });
  const general = attestations.filter(
    (attestation) => attestation.code !== JURISPRUDENCE_ATTESTATION_CODE,
  );
  const askingForJurisprudence = chosen.filter(
    (choice) => choice.jurisprudence_requirement === "attestation",
  );
  const jurisprudence = askingForJurisprudence.length
    ? attestations.find(
        (attestation) => attestation.code === JURISPRUDENCE_ATTESTATION_CODE,
      )
    : undefined;
  const accepted = jurisprudence ? [...general, jurisprudence] : general;
  // The error summary has one link for all the general attestations. It goes to the first checkbox.
  const generalId = general.length > 0 ? attestationId(general[0].code) : "";

  async function apply(swornName: string) {
    setErrorKey(null);
    try {
      await applyForPrivileges({
        remote_state_codes: chosen.map((choice) => choice.code),
        attestations: accepted.map(({ code, version }) => ({ code, version })),
        sworn: true,
        sworn_name: swornName,
        proof_document_ids: Object.fromEntries(
          chosen
            .filter(
              (choice) =>
                choice.jurisprudence_requirement === "proof_upload" &&
                selection.proofs[choice.code],
            )
            .map((choice) => [choice.code, selection.proofs[choice.code].id]),
        ),
      });
      clearSelection();
      router.push("/privileges/checkout");
    } catch (error) {
      const code = error instanceof ApiError ? error.code : "";
      if (code === "ATTESTATIONS_OUT_OF_DATE") {
        onAttestationsChanged();
      } else {
        setErrorKey(ERROR_KEY_BY_CODE[code] ?? "save");
      }
    }
  }

  const validateThenApply = (event: FormEvent) => {
    event.preventDefault();
    const values = form.getValues();
    const found: Problem[] = [];
    if (
      !general.every((attestation) => values[attestationId(attestation.code)])
    ) {
      found.push({ id: generalId, message: t("fix.attestations") });
    }
    // A state's box shows only while the jurisprudence attestation is current.
    (jurisprudence ? askingForJurisprudence : [])
      .filter((choice) => !values[jurisprudenceId(choice.code)])
      .forEach((choice) =>
        found.push({
          id: jurisprudenceId(choice.code),
          message: t("fix.jurisprudence", { state: choice.name }),
        }),
      );
    const swornName = String(values.swornName).trim();
    if (!swornName)
      found.push({ id: "swornName", message: t("fix.swornName") });
    setProblems(found);
    if (found.length === 0) void apply(swornName);
  };

  const problemFor = (id: string) =>
    problems.find((problem) => problem.id === id)?.message;
  const generalProblem = problemFor(generalId);
  return (
    <FormProvider {...form}>
      <Form onSubmit={validateThenApply} large noValidate>
        <PageHeading title={t("attestations.title")} />
        {problems.length > 0 && (
          <ErrorSummary heading={t("fix.continue")} items={problems} />
        )}
        {errorKey && (
          <AlertBanner type="error" heading={t("errors.heading")}>
            {t(`errors.${errorKey}`)}
          </AlertBanner>
        )}
        <p className="text-base">{t("required")}</p>
        <h2>
          {t("attestations.heading", {
            states: listStateNames(chosen.map((choice) => choice.name)),
          })}
        </h2>
        <div
          className={
            generalProblem ? "usa-form-group usa-form-group--error" : undefined
          }
        >
          <Fieldset legend={t("fix.attestationsGroup")} legendStyle="srOnly">
            {generalProblem && (
              <span className="usa-error-message">{generalProblem}</span>
            )}
            {general.map((attestation) => (
              <FormCheckbox
                key={attestation.code}
                id={attestationId(attestation.code)}
                label={attestation.text}
                form={form}
              />
            ))}
          </Fieldset>
        </div>
        {jurisprudence && (
          <>
            <h2>{t("attestations.jurisprudenceHeading")}</h2>
            <p>{t("attestations.jurisprudenceIntro")}</p>
            <ul className="usa-list">
              <li>{jurisprudence.text}</li>
            </ul>
            {askingForJurisprudence.map((choice) => (
              <div
                key={choice.code}
                className={
                  problemFor(jurisprudenceId(choice.code))
                    ? "usa-form-group usa-form-group--error"
                    : undefined
                }
              >
                <h3>{choice.name}</h3>
                {choice.practice_requirements_url && (
                  <p>
                    <a
                      className="usa-link"
                      href={choice.practice_requirements_url}
                    >
                      {t("attestations.practiceRequirements", {
                        state: choice.name,
                      })}
                    </a>
                  </p>
                )}
                {problemFor(jurisprudenceId(choice.code)) && (
                  <span className="usa-error-message">
                    {problemFor(jurisprudenceId(choice.code))}
                  </span>
                )}
                <FormCheckbox
                  id={jurisprudenceId(choice.code)}
                  label={t("attestations.jurisprudence")}
                  form={form}
                />
              </div>
            ))}
          </>
        )}
        <h2>{t("attestations.swornHeading")}</h2>
        <ul className="usa-list">
          <li>{t("attestations.sworn1")}</li>
          <li>{t("attestations.sworn2")}</li>
          <li>{t("attestations.sworn3")}</li>
        </ul>
        <TextField
          id="swornName"
          label={t("attestations.swornName")}
          error={problemFor("swornName")}
        />
        <div className="margin-top-4 display-flex flex-align-center">
          <Button type="submit" className="margin-top-0">
            {t("continue")}
          </Button>
          <Link href="/privileges/states" className="usa-link margin-left-3">
            {t("back")}
          </Link>
        </div>
      </Form>
    </FormProvider>
  );
}

interface AttestationsPageData {
  chosen: StateChoice[];
  selection: PrivilegeSelection;
  attestations: Attestation[];
  lostAChosenState: boolean;
}

/** Loads the states the PA chose and the attestations, then shows step 2. A PA who has not chosen states is sent back to step 1. */
function AttestationsPage() {
  const router = useRouter();
  const [loaded, setLoaded] = useState<AttestationsPageData | null>(null);
  const [failed, setFailed] = useState(false);
  // Raised to load the page again, with a fresh form, after the attestations changed.
  const [reloadCount, setReloadCount] = useState(0);

  useEffect(() => {
    const selection = readSelection();
    if (!selection) {
      router.replace("/privileges/states");
      return undefined;
    }
    let isLatestRequest = true;
    Promise.all([loadPrivilegeOptions(), loadPrivilegeAttestations()])
      .then(([options, attestations]) => {
        const chosen = options.states.filter((choice) =>
          selection.stateCodes.includes(choice.code),
        );
        if (chosen.length === 0) {
          router.replace("/privileges/states");
        } else if (isLatestRequest) {
          setLoaded({
            chosen,
            selection,
            attestations,
            lostAChosenState: chosen.length < selection.stateCodes.length,
          });
        }
      })
      .catch(() => {
        if (isLatestRequest) setFailed(true);
      });
    return () => {
      isLatestRequest = false;
    };
  }, [router, reloadCount]);

  return (
    <PrivilegePage step={1} failed={failed}>
      {loaded && (
        <AttestationsForm
          key={reloadCount}
          chosen={loaded.chosen}
          selection={loaded.selection}
          attestations={loaded.attestations}
          reloadedAfterChange={reloadCount > 0}
          lostAChosenState={loaded.lostAChosenState}
          onAttestationsChanged={() => {
            // The page shows no form until the new wording loads, so the PA cannot accept the old wording.
            setLoaded(null);
            setFailed(false);
            setReloadCount((count) => count + 1);
          }}
        />
      )}
    </PrivilegePage>
  );
}

/** Step 2 of applying for privileges: attestations. */
export default function Page() {
  return (
    <ProtectedRoute>
      <AttestationsPage />
    </ProtectedRoute>
  );
}
