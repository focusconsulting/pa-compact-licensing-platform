"use client";

import {
  Accordion,
  Button,
  Checkbox,
  Fieldset,
  Form,
} from "@trussworks/react-uswds";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { FormEvent, useEffect, useState } from "react";
import { FormProvider, useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";

import PrivilegePage from "src/app/privileges/PrivilegePage";
import ErrorSummary from "src/components/ErrorSummary";
import {
  FilePickerField,
  UploadedDocument,
} from "src/components/FilePickerField";
import PageHeading from "src/components/PageHeading";
import ProtectedRoute from "src/components/ProtectedRoute";
import { State, loadStates, nameOfState } from "src/lib/application";
import { ApiError } from "src/lib/apiError";
import {
  PrivilegeOptions,
  StateChoice,
  formatCents,
  listStateNames,
  loadPrivilegeOptions,
  readPrivilegeSelection,
  storePrivilegeSelection,
} from "src/lib/privileges";

/** The uploaded proof for each state that asks for one, under `proof-<state code>`. */
type ProofFormValues = Record<string, UploadedDocument | undefined>;

/** Something the PA must fix before continuing, with the input the error summary's link moves to. */
interface StatesFormProblem {
  id: string;
  message: string;
}

/** The ID of the heading above the list of states. */
const STATES_HEADING_ID = "states-heading";
/** Returns the ID of the upload field for the proof the state with this code asks for. */
const proofFieldId = (stateCode: string) => `proof-${stateCode}`;
/** Returns the ID of the checkbox for the state with this code. */
const stateCheckboxId = (stateCode: string) => `state-${stateCode}`;
/** Returns what a privilege in this state costs, in cents: the state's fee and the compact's administrative fee. */
const totalFeesCentsForState = (choice: StateChoice) =>
  choice.privilege_fee_cents + choice.administrative_fee_cents;

interface SelectedStatesProps {
  chosenStates: StateChoice[];
}

/** The box beside the list: each chosen state's fees and what it asks for, an upload for each state that asks for proof, and the total. */
function SelectedStates({ chosenStates }: SelectedStatesProps) {
  const { t } = useTranslation("privileges");
  const totalCents = chosenStates.reduce(
    (sum, choice) => sum + totalFeesCentsForState(choice),
    0,
  );
  return (
    <section
      aria-labelledby="selected-states"
      className="bg-base-lightest padding-3 radius-md"
    >
      <h2 id="selected-states" className="margin-top-0 font-sans-lg">
        {t("states.selected", { count: chosenStates.length })}
      </h2>
      {chosenStates.map((choice) => (
        <div key={choice.code} className="margin-bottom-3">
          <h3 className="margin-0 font-sans-sm">{choice.name}</h3>
          <div className="display-flex flex-justify">
            <span>{t("states.privilegeFee")}</span>
            <span>{formatCents(choice.privilege_fee_cents)}</span>
          </div>
          <div className="display-flex flex-justify">
            <span>{t("states.administrativeFee")}</span>
            <span>{formatCents(choice.administrative_fee_cents)}</span>
          </div>
          {choice.jurisprudence_requirement === "attestation" && (
            <ul className="usa-list margin-y-1">
              <li>{t("states.hasJurisprudence")}</li>
            </ul>
          )}
          {choice.jurisprudence_requirement === "proof_upload" && (
            <FilePickerField
              id={proofFieldId(choice.code)}
              label={t("states.proof", { state: choice.name })}
              hint={t("states.proofHint")}
              kind="jurisprudence_proof"
            />
          )}
        </div>
      ))}
      <div className="display-flex flex-justify border-top border-base-light padding-top-2 text-bold font-sans-lg">
        <span>{t("states.total")}</span>
        <span>{formatCents(totalCents)}</span>
      </div>
    </section>
  );
}

interface StatesFormProps {
  options: PrivilegeOptions;
  states: State[];
}

/** Step 1: a checkbox for each state the PA can apply to, beside the states chosen so far. */
function StatesForm({ options, states }: StatesFormProps) {
  const { t } = useTranslation("privileges");
  const router = useRouter();
  const savedSelection = readPrivilegeSelection();
  const availableStateCodes = new Set(
    options.states.map((choice) => choice.code),
  );
  const [chosenCodes, setChosenCodes] = useState<string[]>(
    (savedSelection?.stateCodes ?? []).filter((code) =>
      availableStateCodes.has(code),
    ),
  );
  const form = useForm<ProofFormValues>({
    defaultValues: Object.fromEntries(
      Object.entries(savedSelection?.proofs ?? {}).map(([code, proof]) => [
        proofFieldId(code),
        proof,
      ]),
    ),
  });
  const [problems, setProblems] = useState<StatesFormProblem[]>([]);
  const chosenStates = options.states.filter((choice) =>
    chosenCodes.includes(choice.code),
  );
  /** Returns the name of the state with this two-letter code. */
  const stateNameForCode = (code: string) => nameOfState(states, code);

  /** Adds the state with this code to the chosen states when `checked`, or takes it out. */
  const setStateChosen = (code: string, checked: boolean) =>
    setChosenCodes((codes) =>
      checked
        ? [...codes, code]
        : codes.filter((chosenCode) => chosenCode !== code),
    );

  /** Shows what the PA must fix, or stores what they chose and goes to step 2 when nothing must be. */
  const validateThenContinue = (event: FormEvent) => {
    event.preventDefault();
    // A PA who already has a privilege or request in every open state has no checkbox, so the
    // error moves them to the heading instead.
    const firstCheckbox = options.states.length
      ? stateCheckboxId(options.states[0].code)
      : STATES_HEADING_ID;
    const problemsFound: StatesFormProblem[] = [];
    if (chosenStates.length === 0) {
      problemsFound.push({ id: firstCheckbox, message: t("fix.noState") });
    } else if (chosenStates.length > options.max_states) {
      problemsFound.push({
        id: firstCheckbox,
        message: t("fix.tooMany", { count: options.max_states }),
      });
    }
    const proofs: Record<string, UploadedDocument> = {};
    chosenStates
      .filter((choice) => choice.jurisprudence_requirement === "proof_upload")
      .forEach((choice) => {
        const proof = form.getValues(proofFieldId(choice.code));
        if (proof) {
          proofs[choice.code] = proof;
        } else {
          problemsFound.push({
            id: proofFieldId(choice.code),
            message: t("fix.proof", { state: choice.name }),
          });
        }
      });
    setProblems(problemsFound);
    if (problemsFound.length > 0) return;
    storePrivilegeSelection({
      stateCodes: chosenStates.map((choice) => choice.code),
      proofs,
    });
    router.push("/privileges/attestations");
  };

  const stateChoiceProblem = problems.find((problem) =>
    problem.id.startsWith("state-"),
  );
  return (
    <FormProvider {...form}>
      <Form
        onSubmit={validateThenContinue}
        large
        noValidate
        className="maxw-none"
      >
        <PageHeading title={t("states.title")} intro={t("states.intro")} />
        {problems.length > 0 && (
          <ErrorSummary heading={t("fix.continue")} items={problems} />
        )}
        <h2 id={STATES_HEADING_ID} tabIndex={-1}>
          {t("states.heading")}
        </h2>
        <p className="text-base">
          {t("states.notListed", {
            state: stateNameForCode(options.qualifying_license_state_code),
          })}
        </p>
        {options.not_open.length > 0 && (
          <p className="text-base">
            {t("states.notOpen", {
              states: listStateNames(options.not_open.map(stateNameForCode)),
            })}
          </p>
        )}
        {options.held_or_applied_to.length > 0 && (
          <Accordion
            bordered
            iconPosition="end"
            className="margin-bottom-2 desktop:grid-col-8"
            items={[
              {
                id: "held-or-applied",
                title: t("states.heldOrApplied", {
                  count: options.held_or_applied_to.length,
                }),
                content: (
                  <ul className="usa-list">
                    {options.held_or_applied_to.map((code) => (
                      <li key={code}>{stateNameForCode(code)}</li>
                    ))}
                  </ul>
                ),
                expanded: false,
                headingLevel: "h3",
              },
            ]}
          />
        )}
        <div className="grid-row grid-gap">
          <div
            className={
              stateChoiceProblem
                ? "desktop:grid-col-8 usa-form-group usa-form-group--error margin-top-0"
                : "desktop:grid-col-8"
            }
          >
            <Fieldset legend={t("states.heading")} legendStyle="srOnly">
              {stateChoiceProblem && (
                <span className="usa-error-message">
                  {stateChoiceProblem.message}
                </span>
              )}
              <div className="grid-row grid-gap-2">
                {options.states.map((choice) => (
                  <div key={choice.code} className="tablet:grid-col-6">
                    <Checkbox
                      id={stateCheckboxId(choice.code)}
                      name="states"
                      label={choice.name}
                      tile
                      checked={chosenCodes.includes(choice.code)}
                      onChange={(event) =>
                        setStateChosen(choice.code, event.target.checked)
                      }
                    />
                  </div>
                ))}
              </div>
            </Fieldset>
          </div>
          <div className="desktop:grid-col-4 margin-top-2">
            <SelectedStates chosenStates={chosenStates} />
          </div>
        </div>
        <div className="margin-top-4 display-flex flex-align-center">
          <Button type="submit" className="margin-top-0">
            {t("continue")}
          </Button>
          <Link href="/privileges" className="usa-link margin-left-3">
            {t("back")}
          </Link>
        </div>
      </Form>
    </FormProvider>
  );
}

/** What step 1 needs before it can show its form. */
interface StatesPageData {
  options: PrivilegeOptions;
  states: State[];
}

/** Loads the states the PA can apply to, then shows step 1. A PA who cannot apply is sent to the dashboard, which says why. */
function StatesPage() {
  const router = useRouter();
  const [loaded, setLoaded] = useState<StatesPageData | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let isLatestRequest = true;
    Promise.all([loadPrivilegeOptions(), loadStates()])
      .then(([options, states]) => {
        // `nameOfState` throws for a state code that is not listed. Checking every code here
        // fails the load, so that showing the page later cannot throw.
        [
          options.qualifying_license_state_code,
          ...options.held_or_applied_to,
          ...options.not_open,
        ].forEach((code) => nameOfState(states, code));
        if (isLatestRequest) setLoaded({ options, states });
      })
      .catch((error: unknown) => {
        if (
          error instanceof ApiError &&
          error.code === "NOT_ELIGIBLE_FOR_PRIVILEGES"
        ) {
          router.replace("/dashboard");
        } else if (isLatestRequest) {
          setFailed(true);
        }
      });
    return () => {
      isLatestRequest = false;
    };
  }, [router]);

  return (
    <PrivilegePage step={0} failed={failed} wide>
      {loaded && <StatesForm options={loaded.options} states={loaded.states} />}
    </PrivilegePage>
  );
}

/** Step 1 of applying for privileges: choose states. */
export default function Page() {
  return (
    <ProtectedRoute>
      <StatesPage />
    </ProtectedRoute>
  );
}
