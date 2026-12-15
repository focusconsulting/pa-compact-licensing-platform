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

const NUMBER_ID = "licenseNumber";
const STATUS_ID = "licenseStatus";
const STATUS_DATE_ID = "licenseStatusEffectiveOn";
const ISSUED_ID = "licenseIssuedOn";
const EXPIRES_ID = "licenseExpiresOn";

/** The statuses a state reports for a license, in the order the select lists them. */
const STATUSES: LicenseStatus[] = [
  "active",
  "expired",
  "lapsed",
  "inactive",
  "terminated",
];

interface Values {
  [STATUS_ID]: LicenseStatus;
  [STATUS_DATE_ID]: string | null;
  [ISSUED_ID]: string | null;
  [EXPIRES_ID]: string | null;
}

/** What is still missing, or must be fixed, when staff try to save the license. */
type Missing = "statusDate" | "statusDateNotReal" | "issued" | "expires";

/** The input an error summary link moves to for each item. */
const INPUT_FOR: Record<Missing, string> = {
  statusDate: `${STATUS_DATE_ID}Month`,
  statusDateNotReal: `${STATUS_DATE_ID}Month`,
  issued: `${ISSUED_ID}Month`,
  expires: `${EXPIRES_ID}Month`,
};

/** Whether an optional date is partly filled in, or filled in with a day that doesn't exist. `filledParts` is how many of its month, day, and year are filled in. */
const isOptionalDateWrong = (value: string | null, filledParts: number) =>
  value ? !isRealDate(value) : filledParts > 0;

/** One of the license's dates, with its message above the inputs when it must be fixed. */
function LicenseDate({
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
  const form = useForm<Values>({
    defaultValues: {
      [STATUS_ID]: "active",
      [STATUS_DATE_ID]: null,
      [ISSUED_ID]: null,
      [EXPIRES_ID]: null,
    },
  });
  const [unrestricted, setUnrestricted] = useState(true);
  const [missing, setMissing] = useState<Missing[]>([]);
  const [wasRefused, setWasRefused] = useState(false);
  const issuedParts = useRef(0);
  const expiresParts = useRef(0);
  const [isSaving, setIsSaving] = useState(false);

  const save = (event: FormEvent) => {
    event.preventDefault();
    const values = form.getValues();
    const stillMissing: Missing[] = [];
    if (!values[STATUS_DATE_ID]) stillMissing.push("statusDate");
    else if (!isRealDate(values[STATUS_DATE_ID]))
      stillMissing.push("statusDateNotReal");
    if (isOptionalDateWrong(values[ISSUED_ID], issuedParts.current))
      stillMissing.push("issued");
    if (isOptionalDateWrong(values[EXPIRES_ID], expiresParts.current))
      stillMissing.push("expires");
    setMissing(stillMissing);
    setWasRefused(false);
    if (stillMissing.length > 0) return;
    setIsSaving(true);
    saveLicense(stateCode, {
      license_number: licenseNumber,
      state_reported_status: values[STATUS_ID],
      status_effective_on: String(values[STATUS_DATE_ID]),
      issued_on: values[ISSUED_ID],
      expires_on: values[EXPIRES_ID],
      is_unrestricted: unrestricted,
    })
      .then(onSaved)
      .catch(() => {
        setWasRefused(true);
        setIsSaving(false);
      });
  };

  const fix = (item: Missing) =>
    missing.includes(item) ? t(`licenseEntry.missing.${item}`) : undefined;

  return (
    <section className="margin-bottom-4">
      <h2>{t("licenseEntry.heading")}</h2>
      <p>{t("licenseEntry.intro", { state: stateName })}</p>
      {missing.length > 0 && (
        <ErrorSummary
          heading={t("licenseEntry.missing.heading")}
          items={missing.map((item) => ({
            id: INPUT_FOR[item],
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
        <Form onSubmit={save} large noValidate>
          <DisplayField
            id={NUMBER_ID}
            label={t("licenseEntry.number")}
            value={licenseNumber}
            hint={t("licenseEntry.numberHint")}
          />
          <SelectField
            id={STATUS_ID}
            label={t("licenseEntry.status")}
            required
            placeholder=""
            options={STATUSES.map((status) => [
              status,
              tStatus(`license.${status}`),
            ])}
          />
          <LicenseDate
            id={STATUS_DATE_ID}
            name={t("licenseEntry.statusDate.name")}
            legend={
              <>
                {t("licenseEntry.statusDate.label")}
                <span className="usa-hint display-block">
                  {t("licenseEntry.statusDate.hint")}
                </span>
              </>
            }
            error={fix("statusDate") ?? fix("statusDateNotReal")}
          />
          <LicenseDate
            id={ISSUED_ID}
            name={t("licenseEntry.issuedName")}
            legend={t("licenseEntry.issued")}
            optional
            error={fix("issued")}
            onPartsChange={(filledParts) => {
              issuedParts.current = filledParts;
            }}
          />
          <LicenseDate
            id={EXPIRES_ID}
            name={t("licenseEntry.expiresName")}
            legend={t("licenseEntry.expires")}
            optional
            error={fix("expires")}
            onPartsChange={(filledParts) => {
              expiresParts.current = filledParts;
            }}
          />
          <Checkbox
            id="licenseUnrestricted"
            name="licenseUnrestricted"
            label={t("licenseEntry.unrestricted")}
            checked={unrestricted}
            onChange={(event) => setUnrestricted(event.target.checked)}
          />
          <Button type="submit" disabled={isSaving}>
            {t("licenseEntry.save")}
          </Button>
        </Form>
      </FormProvider>
    </section>
  );
}
