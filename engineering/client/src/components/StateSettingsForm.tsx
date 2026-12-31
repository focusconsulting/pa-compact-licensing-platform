import {
  Button,
  Checkbox,
  Fieldset,
  Form,
  Radio,
} from "@trussworks/react-uswds";
import { FormEvent, useEffect, useRef, useState } from "react";
import { FormProvider, useForm, useFormContext } from "react-hook-form";
import { useTranslation } from "react-i18next";

import AlertBanner from "src/components/AlertBanner";
import { DateFields } from "src/components/DateFields";
import ErrorSummary from "src/components/ErrorSummary";
import FeeField from "src/components/FeeField";
import PageHeading from "src/components/PageHeading";
import { TextField } from "src/components/TextField";
import { isRealDate } from "src/lib/dates";
import {
  NOTIFICATION_EMAIL_LIST_FIELDS,
  PROOF_REQUIREMENT_OPTIONS,
  PROOF_REQUIREMENT_FIELDS,
  type CommissionStateSettingsUpdate,
  type ProofRequirement,
  type StateSettings,
  type StateSettingsUpdate,
  centsToDollars,
  dollarsToCents,
  emailsLookValid,
  splitEmails,
} from "src/lib/settings";

type ProofRequirementField = (typeof PROOF_REQUIREMENT_FIELDS)[number];
type NotificationEmailListField =
  (typeof NOTIFICATION_EMAIL_LIST_FIELDS)[number];

/**
 * What the form holds while it is edited, as the text typed into each field. The last three are
 * sent only from the Commission's view: the date the state became a member, whether it can be a
 * state of qualifying license (the state a PA holds the license they join the compact with), and
 * the Commission's note on why it cannot be one yet.
 */
interface StateSettingsFormValues
  extends
    Record<ProofRequirementField, ProofRequirement>,
    Record<NotificationEmailListField, string> {
  fee: string;
  practiceUrl: string;
  contactName: string;
  contactEmail: string;
  contactPhone: string;
  memberSince: string | null;
  canBeStateOfQualifyingLicense: boolean;
  stateOfQualifyingLicenseNote: string;
}

/** Each thing the form can ask the user to fix before it saves, in the order the fields come on the page. */
type StateSettingsProblem =
  | "memberSince"
  | "fee"
  | "practiceUrl"
  | NotificationEmailListField
  | "contactName"
  | "contactEmail"
  | "contactEmailFormat";

/** The ID of the input each problem is about, where it differs from the problem's name. The error summary links to it and the field shows the message. */
const INPUT_ID_FOR_PROBLEM: Partial<Record<StateSettingsProblem, string>> = {
  memberSince: "memberSinceMonth",
  contactEmailFormat: "contactEmail",
};

/** How many parts a date has: month, day and year. */
const DATE_PARTS_COUNT = 3;

const HTTPS_URL_PATTERN = /^https:\/\/\S+$/;

/**
 * Returns whether the Commission left the membership date partly filled or impossible.
 * `filledParts` is how many of the month, day and year are filled in. A partly filled date is
 * stored as empty, which would end the state's membership, so it must not be saved.
 */
function isMemberSinceDateInvalid(
  values: StateSettingsFormValues,
  filledParts: number,
): boolean {
  if (filledParts > 0 && filledParts < DATE_PARTS_COUNT) return true;
  return values.memberSince !== null && !isRealDate(values.memberSince);
}

/** Returns `settings`, as the API sent them, as the text each field of the form starts with. */
function formValuesFromStateSettings(
  settings: StateSettings,
): StateSettingsFormValues {
  const { status, administrator } = settings;
  return {
    fee: centsToDollars(settings.privilege_fee_cents),
    jurisprudence_requirement: settings.jurisprudence_requirement,
    supervision_agreement_requirement:
      settings.supervision_agreement_requirement,
    prescriptive_authority_requirement:
      settings.prescriptive_authority_requirement,
    other_compliance_requirement: settings.other_compliance_requirement,
    practiceUrl: settings.practice_requirements_url ?? "",
    applications_emails: settings.applications_emails.join(", "),
    privileges_emails: settings.privileges_emails.join(", "),
    discipline_emails: settings.discipline_emails.join(", "),
    contactName: administrator?.name ?? "",
    contactEmail: administrator?.email ?? "",
    contactPhone: administrator?.phone ?? "",
    memberSince: status.member_effective_on,
    canBeStateOfQualifyingLicense: status.can_be_sql,
    stateOfQualifyingLicenseNote: status.can_be_sql_note ?? "",
  };
}

/**
 * Returns what must be fixed in `values` before the form is saved, in the order the fields come
 * on the page. `memberSinceFilledParts` is how many of the month, day and year of the membership
 * date are filled in. In the Commission's view the membership date is checked and the fee may be
 * left empty, as when the Commission adds a member before the state sets its fee.
 */
function findStateSettingsProblems(
  values: StateSettingsFormValues,
  isCommissionView: boolean,
  memberSinceFilledParts: number,
): StateSettingsProblem[] {
  const found: StateSettingsProblem[] = [];
  if (
    isCommissionView &&
    isMemberSinceDateInvalid(values, memberSinceFilledParts)
  ) {
    found.push("memberSince");
  }
  const fee = values.fee.trim();
  if ((fee || !isCommissionView) && dollarsToCents(fee) === null)
    found.push("fee");
  const url = values.practiceUrl.trim();
  if (url && !HTTPS_URL_PATTERN.test(url)) found.push("practiceUrl");
  NOTIFICATION_EMAIL_LIST_FIELDS.forEach((list) => {
    if (!emailsLookValid(splitEmails(values[list]))) found.push(list);
  });
  const name = values.contactName.trim();
  const email = values.contactEmail.trim();
  const phone = values.contactPhone.trim();
  // The contact is sent only with a name, so an address or phone without one would be lost.
  if ((email || phone) && !name) found.push("contactName");
  if (name && !email) found.push("contactEmail");
  if (email && !emailsLookValid([email])) found.push("contactEmailFormat");
  return found;
}

/** Returns the form's `values` as the body the API takes to save a state's settings. */
function stateSettingsUpdateFromFormValues(
  values: StateSettingsFormValues,
): StateSettingsUpdate {
  const name = values.contactName.trim();
  return {
    privilege_fee_cents: dollarsToCents(values.fee),
    jurisprudence_requirement: values.jurisprudence_requirement,
    supervision_agreement_requirement: values.supervision_agreement_requirement,
    prescriptive_authority_requirement:
      values.prescriptive_authority_requirement,
    other_compliance_requirement: values.other_compliance_requirement,
    practice_requirements_url: values.practiceUrl.trim() || null,
    applications_emails: splitEmails(values.applications_emails),
    privileges_emails: splitEmails(values.privileges_emails),
    discipline_emails: splitEmails(values.discipline_emails),
    administrator: name
      ? {
          name,
          email: values.contactEmail.trim(),
          phone: values.contactPhone.trim() || null,
        }
      : null,
  };
}

/** The state's status in the compact (whether it is live and can be a state of qualifying license), which only the Commission changes, as the state's administrator sees it. */
function StateStatusSummary({ settings }: { settings: StateSettings }) {
  const { t } = useTranslation("settings");
  const { status } = settings;
  const stateName = status.name;
  let stateOfQualifyingLicenseLine = t("state.stateOfQualifyingLicenseNo");
  if (status.can_be_sql)
    stateOfQualifyingLicenseLine = t("state.stateOfQualifyingLicenseYes");
  else if (status.can_be_sql_note)
    stateOfQualifyingLicenseLine = t("state.stateOfQualifyingLicenseNotYet", {
      note: status.can_be_sql_note,
    });
  return (
    <div className="bg-base-lightest border-1px border-base-lighter padding-2 margin-y-3">
      <h2 className="margin-top-0 font-sans-md">{t("state.statusHeading")}</h2>
      <ul className="usa-list margin-bottom-0">
        <li>
          {t(status.is_live ? "state.liveYes" : "state.liveNo", {
            state: stateName,
          })}
        </li>
        <li>{stateOfQualifyingLicenseLine}</li>
        <li>{t("state.commissionOnly")}</li>
      </ul>
    </div>
  );
}

/** The fields with which the Commission edits the state's status in the compact. */
function StateStatusFields({
  stateName,
  dateError,
  onDatePartsChange,
}: {
  stateName: string;
  /** What to fix in the membership date, when the form found a problem with it. */
  dateError?: string;
  /** Called with how many of the month, day and year are filled in, each time one changes. */
  onDatePartsChange: (filledParts: number) => void;
}) {
  const { t } = useTranslation("settings");
  const { register } = useFormContext<StateSettingsFormValues>();
  const canBeStateOfQualifyingLicenseCheckbox = register(
    "canBeStateOfQualifyingLicense",
  );
  return (
    <Fieldset legend={t("state.statusHeading")} legendStyle="large">
      <Fieldset legend={t("state.memberSince")}>
        <span className="usa-hint">
          {t("state.memberSinceHint", { state: stateName })}
        </span>
        {dateError && (
          <span className="usa-error-message" id="memberSinceError">
            {dateError}
          </span>
        )}
        <DateFields
          id="memberSince"
          name=""
          optionalMonth
          optionalDay
          optionalYear
          error={Boolean(dateError)}
          onPartsChange={onDatePartsChange}
        />
      </Fieldset>
      <Checkbox
        id="canBeStateOfQualifyingLicense"
        label={t("state.canBeStateOfQualifyingLicense", { state: stateName })}
        labelDescription={t("state.canBeStateOfQualifyingLicenseHint", {
          state: stateName,
        })}
        inputRef={canBeStateOfQualifyingLicenseCheckbox.ref}
        name={canBeStateOfQualifyingLicenseCheckbox.name}
        onChange={canBeStateOfQualifyingLicenseCheckbox.onChange}
        onBlur={canBeStateOfQualifyingLicenseCheckbox.onBlur}
      />
      <TextField
        id="stateOfQualifyingLicenseNote"
        label={t("state.stateOfQualifyingLicenseNote")}
        hint={t("state.stateOfQualifyingLicenseNoteHint")}
        optional
      />
    </Fieldset>
  );
}

/** Asks what a PA must give as one proof: nothing, a checkbox to confirm it, or a document upload. */
function ProofQuestion({
  requirement,
}: {
  requirement: ProofRequirementField;
}) {
  const { t } = useTranslation("settings");
  const { register } = useFormContext<StateSettingsFormValues>();
  const field = register(requirement);
  return (
    <Fieldset legend={t(`state.${requirement}`)} className="margin-bottom-3">
      {PROOF_REQUIREMENT_OPTIONS.map((answer) => (
        <Radio
          key={answer}
          id={`${requirement}-${answer}`}
          label={t(`state.answer.${answer}`)}
          value={answer}
          inputRef={field.ref}
          name={field.name}
          onChange={field.onChange}
          onBlur={field.onBlur}
        />
      ))}
    </Fieldset>
  );
}

/** What the form sends to be saved: the state's settings, and its status in the compact when the Commission edits them. */
export type StateSettingsSaveBody = StateSettingsUpdate &
  Partial<
    Pick<
      CommissionStateSettingsUpdate,
      "member_effective_on" | "can_be_sql" | "can_be_sql_note"
    >
  >;

export interface StateSettingsFormProps {
  settings: StateSettings;
  /** The Commission's view: the fee may be empty and the state's status in the compact is editable. */
  isCommissionView?: boolean;
  /** Saves the form; the API's answer replaces what the form shows. */
  onSave: (body: StateSettingsSaveBody) => Promise<StateSettings>;
}

/**
 * A state's settings form: its fee, what a PA must provide, its practice requirements
 * link, who gets its emails, and its contact for other states. The state's status is read
 * only for its administrator and editable for the Commission.
 */
export default function StateSettingsForm({
  settings,
  isCommissionView = false,
  onSave,
}: StateSettingsFormProps) {
  const { t } = useTranslation("settings");
  const form = useForm<StateSettingsFormValues>({
    defaultValues: formValuesFromStateSettings(settings),
  });
  const [savedSettings, setSavedSettings] = useState(settings);
  const [problemsFound, setProblemsFound] = useState<StateSettingsProblem[]>(
    [],
  );
  const [outcome, setOutcome] = useState<"saved" | "failed" | null>(null);
  // While a save runs the form is disabled, so it can't be sent twice or edited and then reset.
  const [isSaving, setIsSaving] = useState(false);
  const stateName = savedSettings.status.name;
  /** Returns the message for the first problem found with the input whose ID is `field`, or undefined when it has none. */
  const errorMessageForField = (field: string) => {
    const problem = problemsFound.find(
      (found) => (INPUT_ID_FOR_PROBLEM[found] ?? found) === field,
    );
    return problem ? t(`fix.${problem}`) : undefined;
  };
  // The outcome shows at the top of a long form, so it takes focus, as the error summary does.
  const outcomeRef = useRef<HTMLDivElement>(null);
  // How many of the month, day and year of the membership date are filled in. The form stores an
  // empty value until all three are, so it cannot tell a date left partly filled from one left empty.
  const memberSinceFilledParts = useRef(
    settings.status.member_effective_on ? DATE_PARTS_COUNT : 0,
  );
  useEffect(() => {
    if (outcome) outcomeRef.current?.focus();
  }, [outcome]);

  /** Sends the form's `values` to `onSave`, with the state's status as well in the Commission's view. */
  const saveFormValues = (values: StateSettingsFormValues) =>
    onSave({
      ...stateSettingsUpdateFromFormValues(values),
      ...(isCommissionView
        ? {
            member_effective_on: values.memberSince,
            can_be_sql: values.canBeStateOfQualifyingLicense,
            can_be_sql_note: values.stateOfQualifyingLicenseNote.trim() || null,
          }
        : {}),
    });

  /** Shows what must be fixed, or saves the form when nothing must be, and then shows the settings as saved. */
  const validateThenSave = (event: FormEvent) => {
    event.preventDefault();
    const values = form.getValues();
    const found = findStateSettingsProblems(
      values,
      isCommissionView,
      memberSinceFilledParts.current,
    );
    setProblemsFound(found);
    setOutcome(null);
    if (found.length > 0 || isSaving) return;
    setIsSaving(true);
    saveFormValues(values)
      .then((saved) => {
        setSavedSettings(saved);
        form.reset(formValuesFromStateSettings(saved));
        setOutcome("saved");
      })
      .catch(() => setOutcome("failed"))
      .finally(() => setIsSaving(false));
  };

  return (
    <FormProvider {...form}>
      <Form onSubmit={validateThenSave} large noValidate>
        <PageHeading title={t("state.title", { state: stateName })} />
        <p className="usa-hint">{t("state.required")}</p>
        {problemsFound.length > 0 && (
          <ErrorSummary
            heading={t("fix.heading")}
            items={problemsFound.map((problem) => ({
              id: INPUT_ID_FOR_PROBLEM[problem] ?? problem,
              message: t(`fix.${problem}`),
            }))}
          />
        )}
        <div ref={outcomeRef} tabIndex={-1}>
          {outcome === "saved" && (
            <AlertBanner type="success" slim>
              {t("state.saved")}
            </AlertBanner>
          )}
          {outcome === "failed" && (
            <AlertBanner type="error" heading={t("errors.heading")}>
              {t("errors.save")}
            </AlertBanner>
          )}
        </div>
        <fieldset disabled={isSaving} className="usa-fieldset">
          {isCommissionView ? (
            <StateStatusFields
              stateName={stateName}
              dateError={errorMessageForField("memberSinceMonth")}
              onDatePartsChange={(filledParts) => {
                memberSinceFilledParts.current = filledParts;
              }}
            />
          ) : (
            <StateStatusSummary settings={savedSettings} />
          )}

          <h2>{t("state.feesHeading")}</h2>
          <FeeField
            id="fee"
            label={t("state.fee", { state: stateName })}
            hint={t("state.feeHint", { state: stateName })}
            error={errorMessageForField("fee")}
            optional={isCommissionView}
          />
          <p>{t("state.feeHistory")}</p>

          <h2>{t("state.provideHeading")}</h2>
          {PROOF_REQUIREMENT_FIELDS.map((requirement) => (
            <ProofQuestion key={requirement} requirement={requirement} />
          ))}

          <h2>{t("state.practiceHeading")}</h2>
          <TextField
            id="practiceUrl"
            type="url"
            label={t("state.practiceUrl", { state: stateName })}
            hint={t("state.practiceUrlHint", { state: stateName })}
            optional
            showOptional={false}
            error={errorMessageForField("practiceUrl")}
          />

          <h2>{t("state.emailsHeading")}</h2>
          <p>{t("state.emailsIntro")}</p>
          {NOTIFICATION_EMAIL_LIST_FIELDS.map((list) => (
            <TextField
              key={list}
              id={list}
              label={t(`state.${list}`, { state: stateName })}
              optional
              showOptional={false}
              error={errorMessageForField(list)}
            />
          ))}

          <h2>{t("state.contactHeading")}</h2>
          <p>{t("state.contactIntro")}</p>
          <TextField
            id="contactName"
            label={t("state.contactName")}
            optional
            showOptional={false}
            error={errorMessageForField("contactName")}
          />
          <TextField
            id="contactEmail"
            type="email"
            label={t("state.contactEmail")}
            optional
            showOptional={false}
            error={errorMessageForField("contactEmail")}
          />
          <TextField
            id="contactPhone"
            type="tel"
            label={t("state.contactPhone")}
            optional
            showOptional={false}
          />
          <Button type="submit" className="margin-top-4">
            {t("state.save")}
          </Button>
        </fieldset>
      </Form>
    </FormProvider>
  );
}
