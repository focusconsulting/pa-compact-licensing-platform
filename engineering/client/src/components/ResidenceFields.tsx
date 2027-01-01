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

/** The most characters the API takes in each address field. It must match the `max_length` the API sets for the address fields, in `engineering/api/licensing_api/routes/profile.py`; nothing checks that it does. */
const MAX_ADDRESS_LINE_LENGTH = 200;

/** Returns the form's values for the address saved in `profile`, or empty ones when the PA has none. */
export function residenceValues(profile: Profile): ResidenceValues {
  return {
    residenceLine1: profile.residence?.line1 ?? "",
    residenceLine2: profile.residence?.line2 ?? "",
    residenceCity: profile.residence?.city ?? "",
    residenceRegion: profile.residence?.region ?? null,
    residenceZip: profile.residence?.postal_code ?? "",
  };
}

/** Returns the address to save from the form's `values`. The API takes only US addresses, because legal papers are sent to this one by mail. */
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
  /** Whether the address is the page's only form, so the page's title and intro stand in for the legend and hint. */
  onItsOwnPage?: boolean;
}

/** The PA's primary residence address: street, a second line, city, state, and ZIP code. */
export default function ResidenceFields({
  states,
  errors,
  className,
  onItsOwnPage = false,
}: ResidenceFieldsProps) {
  const { t } = useTranslation("address");
  return (
    <Fieldset
      legend={t("residence.legend")}
      legendStyle={onItsOwnPage ? "srOnly" : "default"}
      className={className}
    >
      {!onItsOwnPage && <span className="usa-hint">{t("residence.hint")}</span>}
      <TextField
        id="residenceLine1"
        label={t("residence.street")}
        hint={t("residence.streetHint")}
        error={errors.residenceLine1}
        autoComplete="address-line1"
        maxLength={MAX_ADDRESS_LINE_LENGTH}
      />
      <TextField
        id="residenceLine2"
        label={t("residence.line2")}
        optional
        autoComplete="address-line2"
        maxLength={MAX_ADDRESS_LINE_LENGTH}
      />
      <TextField
        id="residenceCity"
        label={t("residence.city")}
        error={errors.residenceCity}
        autoComplete="address-level2"
        maxLength={MAX_ADDRESS_LINE_LENGTH}
      />
      <SelectField
        id="residenceRegion"
        label={t("residence.state")}
        options={states.map((state) => [state.code, state.name])}
        required
        error={errors.residenceRegion}
        autoComplete="address-level1"
      />
      <TextField
        id="residenceZip"
        label={t("residence.zip")}
        error={errors.residenceZip}
        autoComplete="postal-code"
        maxLength={MAX_ADDRESS_LINE_LENGTH}
      />
    </Fieldset>
  );
}
