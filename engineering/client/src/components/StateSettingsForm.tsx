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
import {
  EMAIL_LISTS,
  PROOF_ANSWERS,
  REQUIREMENTS,
  type CommissionStateSettingsUpdate,
  type ProofRequirement,
  type StateSettings,
  type StateSettingsUpdate,
  centsToDollars,
  dollarsToCents,
  emailsLookValid,
  splitEmails,
} from "src/lib/settings";

type Requirement = (typeof REQUIREMENTS)[number];
type EmailList = (typeof EMAIL_LISTS)[number];

interface Values
  extends Record<Requirement, ProofRequirement>, Record<EmailList, string> {
  fee: string;
  practiceUrl: string;
  contactName: string;
  contactEmail: string;
  contactPhone: string;
  memberSince: string | null;
  acceptsSql: boolean;
  sqlNote: string;
}

/** What to fix, in the order the fields come on the page. */
type Fixable =
  | "memberSince"
  | "fee"
  | "practiceUrl"
  | EmailList
  | "contactName"
  | "contactEmail"
  | "contactEmailFormat";

/** The field each problem is about, for the error summary's link and the field's message. */
const FIELD_OF: Partial<Record<Fixable, string>> = {
  memberSince: "memberSinceMonth",
  contactEmailFormat: "contactEmail",
};

const HTTPS = /^https:\/\/\S+$/;

/** Whether a YYYY-MM-DD value is a day that exists, so not February 31 or a two-digit year. */
function isRealDate(value: string): boolean {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const date = new Date(`${value}T00:00:00Z`);
  // An impossible day such as 99 gives no date at all; one such as February 31 moves into March.
  return !Number.isNaN(date.getTime()) && date.toISOString().startsWith(value);
}

/**
 * Whether the Commission left the membership date partly filled or impossible. A partly filled
 * date is stored as empty, which would end the state's membership, so it must not be saved.
 */
function memberSinceInvalid(values: Values, filledParts: number): boolean {
  if (filledParts > 0 && filledParts < 3) return true;
  return values.memberSince !== null && !isRealDate(values.memberSince);
}

function valuesFrom(settings: StateSettings): Values {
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
    acceptsSql: status.accepts_sql_applications,
    sqlNote: status.sql_applications_note ?? "",
  };
}

/** The Commission may leave the fee empty, as when it adds a member before the state sets one. */
/** ``memberSinceParts`` is how many parts of the membership date are filled, or null outside the Commission's view. */
function problems(values: Values, memberSinceParts: number | null): Fixable[] {
  const found: Fixable[] = [];
  const feeOptional = memberSinceParts !== null;
  if (feeOptional && memberSinceInvalid(values, memberSinceParts)) {
    found.push("memberSince");
  }
  const fee = values.fee.trim();
  if ((fee || !feeOptional) && dollarsToCents(fee) === null) found.push("fee");
  const url = values.practiceUrl.trim();
  if (url && !HTTPS.test(url)) found.push("practiceUrl");
  EMAIL_LISTS.forEach((list) => {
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

function settingsBody(values: Values): StateSettingsUpdate {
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

/** The state's standing, which only the Commission changes, as its administrator sees it. */
function Standing({ settings }: { settings: StateSettings }) {
  const { t } = useTranslation("settings");
  const { status } = settings;
  const state = status.name;
  let sql = t("state.sqlNo");
  if (status.accepts_sql_applications) sql = t("state.sqlYes");
  else if (status.sql_applications_note)
    sql = t("state.sqlNotYet", { note: status.sql_applications_note });
  return (
    <div className="bg-base-lightest border-1px border-base-lighter padding-2 margin-y-3">
      <h2 className="margin-top-0 font-sans-md">{t("state.statusHeading")}</h2>
      <ul className="usa-list margin-bottom-0">
        <li>
          {t(status.is_live ? "state.liveYes" : "state.liveNo", { state })}
        </li>
        <li>{sql}</li>
        <li>{t("state.commissionOnly")}</li>
      </ul>
    </div>
  );
}

/** The state's standing, as the Commission edits it. */
function StandingFields({
  state,
  dateError,
  onDatePartsChange,
}: {
  state: string;
  dateError?: string;
  onDatePartsChange: (filledParts: number) => void;
}) {
  const { t } = useTranslation("settings");
  const { register } = useFormContext<Values>();
  const accepts = register("acceptsSql");
  return (
    <Fieldset legend={t("state.statusHeading")} legendStyle="large">
      <Fieldset legend={t("state.memberSince")}>
        <span className="usa-hint">
          {t("state.memberSinceHint", { state })}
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
        id="acceptsSql"
        label={t("state.acceptsSql", { state })}
        labelDescription={t("state.acceptsSqlHint")}
        inputRef={accepts.ref}
        name={accepts.name}
        onChange={accepts.onChange}
        onBlur={accepts.onBlur}
      />
      <TextField
        id="sqlNote"
        label={t("state.sqlNote")}
        hint={t("state.sqlNoteHint")}
        optional
      />
    </Fieldset>
  );
}

/** One proof: nothing, a checkbox to confirm it, or a document upload. */
function ProofQuestion({ requirement }: { requirement: Requirement }) {
  const { t } = useTranslation("settings");
  const { register } = useFormContext<Values>();
  const field = register(requirement);
  return (
    <Fieldset legend={t(`state.${requirement}`)} className="margin-bottom-3">
      {PROOF_ANSWERS.map((answer) => (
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

/** The form's answers: the state's settings, and its standing when the Commission edits them. */
export type SettingsSave = StateSettingsUpdate &
  Partial<
    Pick<
      CommissionStateSettingsUpdate,
      | "member_effective_on"
      | "accepts_sql_applications"
      | "sql_applications_note"
    >
  >;

export interface StateSettingsFormProps {
  settings: StateSettings;
  /** The Commission's view: the fee may be empty and the state's standing is editable. */
  commission?: boolean;
  /** Saves the form; the API's answer replaces what the form shows. */
  onSave: (body: SettingsSave) => Promise<StateSettings>;
}

/**
 * A state's settings form: its fee, what a PA must provide, its practice requirements
 * link, who gets its emails, and its contact for other states. The state's standing is read
 * only for its administrator and editable for the Commission.
 */
export default function StateSettingsForm({
  settings,
  commission = false,
  onSave,
}: StateSettingsFormProps) {
  const { t } = useTranslation("settings");
  const form = useForm<Values>({ defaultValues: valuesFrom(settings) });
  const [shown, setShown] = useState(settings);
  const [missing, setMissing] = useState<Fixable[]>([]);
  const [outcome, setOutcome] = useState<"saved" | "failed" | null>(null);
  // While a save runs the form is disabled, so it can't be sent twice or edited and then reset.
  const [saving, setSaving] = useState(false);
  const state = shown.status.name;
  const fix = (field: string) => {
    const found = missing.find((item) => (FIELD_OF[item] ?? item) === field);
    return found ? t(`fix.${found}`) : undefined;
  };
  // The outcome shows at the top of a long form, so it takes focus, as the error summary does.
  const outcomeRef = useRef<HTMLDivElement>(null);
  // How many parts of the membership date are filled, which the form's stored value can't tell.
  const memberSinceParts = useRef(settings.status.member_effective_on ? 3 : 0);
  useEffect(() => {
    if (outcome) outcomeRef.current?.focus();
  }, [outcome]);

  const save = (values: Values) =>
    onSave({
      ...settingsBody(values),
      ...(commission
        ? {
            member_effective_on: values.memberSince,
            accepts_sql_applications: values.acceptsSql,
            sql_applications_note: values.sqlNote.trim() || null,
          }
        : {}),
    });

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const values = form.getValues();
    const found = problems(
      values,
      commission ? memberSinceParts.current : null,
    );
    setMissing(found);
    setOutcome(null);
    if (found.length > 0 || saving) return;
    setSaving(true);
    save(values)
      .then((saved) => {
        setShown(saved);
        form.reset(valuesFrom(saved));
        setOutcome("saved");
      })
      .catch(() => setOutcome("failed"))
      .finally(() => setSaving(false));
  };

  return (
    <FormProvider {...form}>
      <Form onSubmit={submit} large noValidate>
        <PageHeading title={t("state.title", { state })} />
        <p className="usa-hint">{t("state.required")}</p>
        {missing.length > 0 && (
          <ErrorSummary
            heading={t("fix.heading")}
            items={missing.map((field) => ({
              id: FIELD_OF[field] ?? field,
              message: t(`fix.${field}`),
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
        <fieldset disabled={saving} className="usa-fieldset">
          {commission ? (
            <StandingFields
              state={state}
              dateError={fix("memberSinceMonth")}
              onDatePartsChange={(filledParts) => {
                memberSinceParts.current = filledParts;
              }}
            />
          ) : (
            <Standing settings={shown} />
          )}

          <h2>{t("state.feesHeading")}</h2>
          <FeeField
            id="fee"
            label={t("state.fee", { state })}
            hint={t("state.feeHint", { state })}
            error={fix("fee")}
            optional={commission}
          />
          <p>{t("state.feeHistory")}</p>

          <h2>{t("state.provideHeading")}</h2>
          {REQUIREMENTS.map((requirement) => (
            <ProofQuestion key={requirement} requirement={requirement} />
          ))}

          <h2>{t("state.practiceHeading")}</h2>
          <TextField
            id="practiceUrl"
            type="url"
            label={t("state.practiceUrl", { state })}
            hint={t("state.practiceUrlHint", { state })}
            optional
            showOptional={false}
            error={fix("practiceUrl")}
          />

          <h2>{t("state.emailsHeading")}</h2>
          <p>{t("state.emailsIntro")}</p>
          {EMAIL_LISTS.map((list) => (
            <TextField
              key={list}
              id={list}
              label={t(`state.${list}`, { state })}
              optional
              showOptional={false}
              error={fix(list)}
            />
          ))}

          <h2>{t("state.contactHeading")}</h2>
          <p>{t("state.contactIntro")}</p>
          <TextField
            id="contactName"
            label={t("state.contactName")}
            optional
            showOptional={false}
            error={fix("contactName")}
          />
          <TextField
            id="contactEmail"
            type="email"
            label={t("state.contactEmail")}
            optional
            showOptional={false}
            error={fix("contactEmail")}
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
