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
  clearPrivilegeSelection,
  listStateNames,
  loadPrivilegeAttestations,
  loadPrivilegeOptions,
  readPrivilegeSelection,
} from "src/lib/privileges";

/** Whether each checkbox is ticked, by its ID, and the name typed in `swornName`. */
type AttestationsFormValues = Record<string, boolean | string>;
/** The key of each message, under `errors` in the privileges translation file, that the form can show when applying fails. */
type AttestationsErrorKey =
  | "save"
  | "statementsChanged"
  | "stateNotAvailable"
  | "documentNotClean"
  | "notEligible";

/** The key of the message for each error code the API gives when it refuses the application. Any other failure shows the `save` message. */
const MESSAGE_KEY_FOR_API_ERROR_CODE: Record<string, AttestationsErrorKey> = {
  STATE_NOT_AVAILABLE: "stateNotAvailable",
  DOCUMENT_NOT_CLEAN: "documentNotClean",
  NOT_ELIGIBLE_FOR_PRIVILEGES: "notEligible",
};

/** Returns the ID of the checkbox for the attestation with this code. */
const attestationCheckboxId = (code: string) => `attestation-${code}`;
/** Returns the ID of the checkbox that confirms the jurisprudence requirement of the state with this code. */
const jurisprudenceCheckboxId = (stateCode: string) =>
  `jurisprudence-${stateCode}`;

/** Something the PA must fix before continuing, with the input the error summary's link moves to. */
interface AttestationsFormProblem {
  id: string;
  message: string;
}

/** A checkbox the PA must tick, marked with an asterisk and registered with `form` under its `id`. */
function RequiredFormCheckbox({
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
  /** The states the PA chose that they can still apply to. */
  chosenStates: StateChoice[];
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
  chosenStates,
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
  const [problems, setProblems] = useState<AttestationsFormProblem[]>([]);
  const [errorKey, setErrorKey] = useState<AttestationsErrorKey | null>(() => {
    if (reloadedAfterChange) return "statementsChanged";
    return lostAChosenState ? "stateNotAvailable" : null;
  });
  const generalAttestations = attestations.filter(
    (attestation) => attestation.code !== JURISPRUDENCE_ATTESTATION_CODE,
  );
  const statesAskingForJurisprudence = chosenStates.filter(
    (choice) => choice.jurisprudence_requirement === "attestation",
  );
  const jurisprudenceAttestation = statesAskingForJurisprudence.length
    ? attestations.find(
        (attestation) => attestation.code === JURISPRUDENCE_ATTESTATION_CODE,
      )
    : undefined;
  const acceptedAttestations = jurisprudenceAttestation
    ? [...generalAttestations, jurisprudenceAttestation]
    : generalAttestations;
  // The error summary has one link for all the general attestations. It goes to the first checkbox.
  const firstGeneralCheckboxId =
    generalAttestations.length > 0
      ? attestationCheckboxId(generalAttestations[0].code)
      : "";

  /** Sends the application for the chosen states, signed with `swornName`, then goes to the payment step. Shows why when the API refuses it. */
  async function applyForChosenStates(swornName: string) {
    setErrorKey(null);
    try {
      await applyForPrivileges({
        remote_state_codes: chosenStates.map((choice) => choice.code),
        attestations: acceptedAttestations.map(({ code, version }) => ({
          code,
          version,
        })),
        sworn: true,
        sworn_name: swornName,
        proof_document_ids: Object.fromEntries(
          chosenStates
            .filter(
              (choice) =>
                choice.jurisprudence_requirement === "proof_upload" &&
                selection.proofs[choice.code],
            )
            .map((choice) => [choice.code, selection.proofs[choice.code].id]),
        ),
      });
      clearPrivilegeSelection();
      router.push("/privileges/checkout");
    } catch (error) {
      const code = error instanceof ApiError ? error.code : "";
      if (code === "ATTESTATIONS_OUT_OF_DATE") {
        onAttestationsChanged();
      } else {
        setErrorKey(MESSAGE_KEY_FOR_API_ERROR_CODE[code] ?? "save");
      }
    }
  }

  /** Shows what the PA must still tick or type, or applies when nothing is missing. */
  const validateThenApply = (event: FormEvent) => {
    event.preventDefault();
    const values = form.getValues();
    const problemsFound: AttestationsFormProblem[] = [];
    if (
      !generalAttestations.every(
        (attestation) => values[attestationCheckboxId(attestation.code)],
      )
    ) {
      problemsFound.push({
        id: firstGeneralCheckboxId,
        message: t("fix.attestations"),
      });
    }
    // A state's box shows only while the jurisprudence attestation is current.
    (jurisprudenceAttestation ? statesAskingForJurisprudence : [])
      .filter((choice) => !values[jurisprudenceCheckboxId(choice.code)])
      .forEach((choice) =>
        problemsFound.push({
          id: jurisprudenceCheckboxId(choice.code),
          message: t("fix.jurisprudence", { state: choice.name }),
        }),
      );
    const swornName = String(values.swornName).trim();
    if (!swornName)
      problemsFound.push({ id: "swornName", message: t("fix.swornName") });
    setProblems(problemsFound);
    if (problemsFound.length === 0) void applyForChosenStates(swornName);
  };

  /** Returns the message for the problem found with the input whose ID is `id`, or undefined when it has none. */
  const messageForInput = (id: string) =>
    problems.find((problem) => problem.id === id)?.message;
  const generalAttestationsMessage = messageForInput(firstGeneralCheckboxId);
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
            states: listStateNames(chosenStates.map((choice) => choice.name)),
          })}
        </h2>
        <div
          className={
            generalAttestationsMessage
              ? "usa-form-group usa-form-group--error"
              : undefined
          }
        >
          <Fieldset legend={t("fix.attestationsGroup")} legendStyle="srOnly">
            {generalAttestationsMessage && (
              <span className="usa-error-message">
                {generalAttestationsMessage}
              </span>
            )}
            {generalAttestations.map((attestation) => (
              <RequiredFormCheckbox
                key={attestation.code}
                id={attestationCheckboxId(attestation.code)}
                label={attestation.text}
                form={form}
              />
            ))}
          </Fieldset>
        </div>
        {jurisprudenceAttestation && (
          <>
            <h2>{t("attestations.jurisprudenceHeading")}</h2>
            <p>{t("attestations.jurisprudenceIntro")}</p>
            <ul className="usa-list">
              <li>{jurisprudenceAttestation.text}</li>
            </ul>
            {statesAskingForJurisprudence.map((choice) => (
              <div
                key={choice.code}
                className={
                  messageForInput(jurisprudenceCheckboxId(choice.code))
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
                {messageForInput(jurisprudenceCheckboxId(choice.code)) && (
                  <span className="usa-error-message">
                    {messageForInput(jurisprudenceCheckboxId(choice.code))}
                  </span>
                )}
                <RequiredFormCheckbox
                  id={jurisprudenceCheckboxId(choice.code)}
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
          error={messageForInput("swornName")}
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

/** What step 2 needs before it can show its form. */
interface AttestationsPageData {
  chosenStates: StateChoice[];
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
    const selection = readPrivilegeSelection();
    if (!selection) {
      router.replace("/privileges/states");
      return undefined;
    }
    let isLatestRequest = true;
    Promise.all([loadPrivilegeOptions(), loadPrivilegeAttestations()])
      .then(([options, attestations]) => {
        const chosenStates = options.states.filter((choice) =>
          selection.stateCodes.includes(choice.code),
        );
        if (chosenStates.length === 0) {
          router.replace("/privileges/states");
        } else if (isLatestRequest) {
          setLoaded({
            chosenStates,
            selection,
            attestations,
            lostAChosenState: chosenStates.length < selection.stateCodes.length,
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
          chosenStates={loaded.chosenStates}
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
