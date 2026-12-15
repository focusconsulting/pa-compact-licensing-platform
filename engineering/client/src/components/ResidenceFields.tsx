import { Fieldset } from "@trussworks/react-uswds";
import { useTranslation } from "react-i18next";

import { SelectField } from "src/components/SelectField";
import { TextField } from "src/components/TextField";
import type { State } from "src/lib/application";
import type { Profile, Residence } from "src/lib/profile";

/** The form's values for a primary residence address. */
export interface ResidenceValues {
  residenceLine1: string;
  residenceLine2: string;
  residenceCity: string;
  residenceRegion: string | null;
  residenceZip: string;
}

/** The address fields a PA must fill in. */
export const REQUIRED_RESIDENCE_FIELDS = [
  "residenceLine1",
  "residenceCity",
  "residenceRegion",
  "residenceZip",
] as const;
export type RequiredResidenceField = (typeof REQUIRED_RESIDENCE_FIELDS)[number];

/** The form's values for the PA's saved address, or empty ones when they have none. */
export function residenceValues(profile: Profile): ResidenceValues {
  return {
    residenceLine1: profile.residence?.line1 ?? "",
    residenceLine2: profile.residence?.line2 ?? "",
    residenceCity: profile.residence?.city ?? "",
    residenceRegion: profile.residence?.region ?? null,
    residenceZip: profile.residence?.postal_code ?? "",
  };
}

/** The address to save from the form's values. The API takes only US addresses, because legal papers are sent to this one by mail. */
export function residenceToSave(values: ResidenceValues): Residence {
  return {
    line1: values.residenceLine1,
    line2: values.residenceLine2.trim() || null,
    city: values.residenceCity,
    region: values.residenceRegion,
    // Required, so never blank.
    postal_code: values.residenceZip.trim(),
    country_code: "US",
  };
}

export interface ResidenceFieldsProps {
  /** Every state, for the state list. */
  states: State[];
  /** What to fix in each field, for the fields that need it. */
  errors: Partial<Record<RequiredResidenceField, string>>;
  className?: string;
}

/** The PA's primary residence address: street, a second line, city, state, and ZIP code. */
export default function ResidenceFields({
  states,
  errors,
  className,
}: ResidenceFieldsProps) {
  const { t } = useTranslation("address");
  return (
    <Fieldset legend={t("residence.legend")} className={className}>
      <span className="usa-hint">{t("residence.hint")}</span>
      <TextField
        id="residenceLine1"
        label={t("residence.street")}
        error={errors.residenceLine1}
      />
      <TextField
        id="residenceLine2"
        label={t("fields.address.address2Title")}
        optional
      />
      <TextField
        id="residenceCity"
        label={t("residence.city")}
        error={errors.residenceCity}
      />
      <SelectField
        id="residenceRegion"
        label={t("fields.address.stateTitle")}
        options={states.map((state) => [state.code, state.name])}
        required
        error={errors.residenceRegion}
      />
      <TextField
        id="residenceZip"
        label={t("fields.address.zipTitle")}
        error={errors.residenceZip}
      />
    </Fieldset>
  );
}
