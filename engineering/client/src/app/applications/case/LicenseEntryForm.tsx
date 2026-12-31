import { Button, Checkbox, Fieldset, Form } from "@trussworks/react-uswds";
import { FormEvent, useRef, useState } from "react";
import { FormProvider, useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";

import AlertBanner from "src/components/AlertBanner";
import { DateFields } from "src/components/DateFields";
import ErrorSummary from "src/components/ErrorSummary";
import DisplayField from "src/components/DisplayField";
import { SelectField } from "src/components/SelectField";
import { type LicenseStatus, saveLicense } from "src/lib/applicationReview";
import { isRealDate } from "src/lib/dates";

// The IDs of the form's inputs. An ID is also the name of the field in `react-hook-form`.
const LICENSE_NUMBER_INPUT_ID = "licenseNumber";
const LICENSE_STATUS_INPUT_ID = "licenseStatus";
const LICENSE_STATUS_DATE_INPUT_ID = "licenseStatusEffectiveOn";
const LICENSE_ISSUED_DATE_INPUT_ID = "licenseIssuedOn";
const LICENSE_EXPIRY_DATE_INPUT_ID = "licenseExpiresOn";

/** The statuses a state reports for a license, in the order the select lists them. */
const LICENSE_STATUS_OPTIONS: LicenseStatus[] = [
  "active",
  "expired",
  "lapsed",
  "inactive",
  "terminated",
];

/** What the form holds through `react-hook-form`: the license's status and its three dates, each date null until its month, day and year are all filled in. */
interface LicenseEntryFormValues {
  [LICENSE_STATUS_INPUT_ID]: LicenseStatus;
  [LICENSE_STATUS_DATE_INPUT_ID]: string | null;
  [LICENSE_ISSUED_DATE_INPUT_ID]: string | null;
  [LICENSE_EXPIRY_DATE_INPUT_ID]: string | null;
}

/** Each thing that can be missing, or must be fixed, when staff try to save the license. */
type LicenseEntryProblem =
  "statusDate" | "statusDateNotReal" | "issued" | "expires";

/** The ID of the input an error summary link moves to for each problem. */
const INPUT_ID_FOR_PROBLEM: Record<LicenseEntryProblem, string> = {
  statusDate: `${LICENSE_STATUS_DATE_INPUT_ID}Month`,
  statusDateNotReal: `${LICENSE_STATUS_DATE_INPUT_ID}Month`,
  issued: `${LICENSE_ISSUED_DATE_INPUT_ID}Month`,
  expires: `${LICENSE_EXPIRY_DATE_INPUT_ID}Month`,
};

/** Returns whether an optional date is partly filled in, or filled in with a day that doesn't exist. `filledParts` is how many of its month, day, and year are filled in. */
const isOptionalDateWrong = (value: string | null, filledParts: number) =>
  value ? !isRealDate(value) : filledParts > 0;

/** One of the license's dates, with its message above the inputs when it must be fixed. */
function LicenseDateFields({
  id,
  legend,
  name,
  optional = false,
  error,
  onPartsChange,
}: {
  id: string;
  legend: React.ReactNode;
  name: string;
  optional?: boolean;
  error?: string;
  /** Called with how many of the month, day, and year are filled in. */
  onPartsChange?: (filledParts: number) => void;
}) {
  return (
    <div
      className={
        error ? "usa-form-group usa-form-group--error" : "usa-form-group"
      }
    >
      <Fieldset legend={legend} legendStyle="default">
        {error && <span className="usa-error-message">{error}</span>}
        <DateFields
          id={id}
          name={name}
          optionalMonth={optional}
          optionalDay={optional}
          optionalYear={optional}
          error={Boolean(error)}
          onPartsChange={onPartsChange}
        />
      </Fieldset>
    </div>
  );
}

export interface LicenseEntryFormProps {
  /** The number the PA gave. The license is saved under it, because the application is matched to the state's record by that number. */
  licenseNumber: string;
  stateCode: string;
  stateName: string;
  /** Called once the license is saved, so the page can load the application again with the state's new record. */
  onSaved: () => void;
}

/**
 * Where staff enter a license from their own system when their state has no record of the one
 * the PA gave. Saving it makes it the state's record, which a decision of eligible then links
 * to the PA.
 */
export default function LicenseEntryForm({
  licenseNumber,
  stateCode,
  stateName,
  onSaved,
}: LicenseEntryFormProps) {
  const { t } = useTranslation("review");
  const { t: tStatus } = useTranslation("status");
  const form = useForm<LicenseEntryFormValues>({
    defaultValues: {
      [LICENSE_STATUS_INPUT_ID]: "active",
      [LICENSE_STATUS_DATE_INPUT_ID]: null,
      [LICENSE_ISSUED_DATE_INPUT_ID]: null,
      [LICENSE_EXPIRY_DATE_INPUT_ID]: null,
    },
  });
  const [isUnrestricted, setIsUnrestricted] = useState(true);
  const [problemsFound, setProblemsFound] = useState<LicenseEntryProblem[]>([]);
  const [wasRefused, setWasRefused] = useState(false);
  const issuedDateFilledParts = useRef(0);
  const expiryDateFilledParts = useRef(0);
  const [isSaving, setIsSaving] = useState(false);

  /** Shows what must be fixed, or saves the license when nothing must be. Calls `onSaved` once it is saved, or shows that it was refused. */
  const validateThenSaveLicense = (event: FormEvent) => {
    event.preventDefault();
    const values = form.getValues();
    const problemsStillFound: LicenseEntryProblem[] = [];
    if (!values[LICENSE_STATUS_DATE_INPUT_ID])
      problemsStillFound.push("statusDate");
    else if (!isRealDate(values[LICENSE_STATUS_DATE_INPUT_ID]))
      problemsStillFound.push("statusDateNotReal");
    if (
      isOptionalDateWrong(
        values[LICENSE_ISSUED_DATE_INPUT_ID],
        issuedDateFilledParts.current,
      )
    )
      problemsStillFound.push("issued");
    if (
      isOptionalDateWrong(
        values[LICENSE_EXPIRY_DATE_INPUT_ID],
        expiryDateFilledParts.current,
      )
    )
      problemsStillFound.push("expires");
    setProblemsFound(problemsStillFound);
    setWasRefused(false);
    if (problemsStillFound.length > 0) return;
    setIsSaving(true);
    saveLicense(stateCode, {
      license_number: licenseNumber,
      state_reported_status: values[LICENSE_STATUS_INPUT_ID],
      status_effective_on: String(values[LICENSE_STATUS_DATE_INPUT_ID]),
      issued_on: values[LICENSE_ISSUED_DATE_INPUT_ID],
      expires_on: values[LICENSE_EXPIRY_DATE_INPUT_ID],
      is_unrestricted: isUnrestricted,
    })
      .then(onSaved)
      .catch(() => {
        setWasRefused(true);
        setIsSaving(false);
      });
  };

  /** Returns the message for `item`, or undefined when that problem was not found. */
  const messageForProblem = (item: LicenseEntryProblem) =>
    problemsFound.includes(item)
      ? t(`licenseEntry.missing.${item}`)
      : undefined;

  return (
    <section className="margin-bottom-4">
      <h2>{t("licenseEntry.heading")}</h2>
      <p>{t("licenseEntry.intro", { state: stateName })}</p>
      {problemsFound.length > 0 && (
        <ErrorSummary
          heading={t("licenseEntry.missing.heading")}
          items={problemsFound.map((item) => ({
            id: INPUT_ID_FOR_PROBLEM[item],
            message: t(`licenseEntry.missing.${item}`),
          }))}
        />
      )}
      {wasRefused && (
        <AlertBanner type="error" heading={t("licenseEntry.refused.heading")}>
          {t("licenseEntry.refused.text")}
        </AlertBanner>
      )}
      <FormProvider {...form}>
        <Form onSubmit={validateThenSaveLicense} large noValidate>
          <DisplayField
            id={LICENSE_NUMBER_INPUT_ID}
            label={t("licenseEntry.number")}
            value={licenseNumber}
            hint={t("licenseEntry.numberHint")}
          />
          <SelectField
            id={LICENSE_STATUS_INPUT_ID}
            label={t("licenseEntry.status")}
            required
            placeholder=""
            options={LICENSE_STATUS_OPTIONS.map((status) => [
              status,
              tStatus(`license.${status}`),
            ])}
          />
          <LicenseDateFields
            id={LICENSE_STATUS_DATE_INPUT_ID}
            name={t("licenseEntry.statusDate.name")}
            legend={
              <>
                {t("licenseEntry.statusDate.label")}
                <span className="usa-hint display-block">
                  {t("licenseEntry.statusDate.hint")}
                </span>
              </>
            }
            error={
              messageForProblem("statusDate") ??
              messageForProblem("statusDateNotReal")
            }
          />
          <LicenseDateFields
            id={LICENSE_ISSUED_DATE_INPUT_ID}
            name={t("licenseEntry.issuedName")}
            legend={t("licenseEntry.issued")}
            optional
            error={messageForProblem("issued")}
            onPartsChange={(filledParts) => {
              issuedDateFilledParts.current = filledParts;
            }}
          />
          <LicenseDateFields
            id={LICENSE_EXPIRY_DATE_INPUT_ID}
            name={t("licenseEntry.expiresName")}
            legend={t("licenseEntry.expires")}
            optional
            error={messageForProblem("expires")}
            onPartsChange={(filledParts) => {
              expiryDateFilledParts.current = filledParts;
            }}
          />
          <Checkbox
            id="licenseUnrestricted"
            name="licenseUnrestricted"
            label={t("licenseEntry.unrestricted")}
            checked={isUnrestricted}
            onChange={(event) => setIsUnrestricted(event.target.checked)}
          />
          <Button type="submit" disabled={isSaving}>
            {t("licenseEntry.save")}
          </Button>
        </Form>
      </FormProvider>
    </section>
  );
}
