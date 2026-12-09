import { Fieldset } from "@trussworks/react-uswds";
import { useTranslation } from "react-i18next";
import { useFormContext } from "react-hook-form";
import { ChangeEvent, useState, useEffect } from "react";

import CountryField from "./CountryField";
import { TextField } from "./TextField";
import "src/styles/form.scss";

export interface AddressFieldsProps {
  id: string;
  label: string;
  hint: string;
  className?: string;
}

// TODO: react-hook-form's `Controller` might simplify how the two address lines are joined (https://github.com/orgs/react-hook-form/discussions/2363).
/**
 * Address lines 1 and 2, city, state, ZIP, and country in one fieldset. The
 * two address lines are stored in the form as one value joined by a newline.
 */
function AddressFields({ id, label, hint, className }: AddressFieldsProps) {
  const { t } = useTranslation(["common", "address"]);
  const form = useFormContext();

  const [initialLine1 = "", initialLine2 = ""] =
    form.getValues(id)?.split("\n") || [];
  const [line1State, setLine1State] = useState(initialLine1);
  const [line2State, setLine2State] = useState(initialLine2);

  function updateValue({
    line1 = null,
    line2 = null,
  }: {
    line1?: string | null;
    line2?: string | null;
  }): void {
    if (line1 != null) setLine1State(line1);
    if (line2 != null) setLine2State(line2);
    const joinedLines = [line1 ?? line1State, line2 ?? line2State].join("\n");
    if (joinedLines !== "\n") form?.setValue(id, joinedLines);
  }

  useEffect(() => {
    const joinedLines = [line1State, line2State].join("\n");
    if (joinedLines !== "\n") form?.setValue(id, joinedLines);
    return () => {
      form?.setValue(id, null);
    };
  }, [form, id, line1State, line2State]);

  return (
    <Fieldset legend={label} className={[className, "legend-lg"].join(" ")}>
      <span className="usa-hint" id="addressHint">
        {hint}
      </span>

      <CountryField
        id={`${id}Country`}
        label={t("address:fields.address.countryTitle")}
      />
      <TextField
        value={line1State}
        id={`${id}Line1`}
        label={t("address:fields.address.address1Title")}
        onChange={(event: ChangeEvent<HTMLInputElement>) =>
          updateValue({ line1: event.target.value })
        }
      />
      <TextField
        value={line2State}
        id={`${id}Line2`}
        label={t("address:fields.address.address2Title")}
        hint={t("address:fields.address.address2Subtitle")}
        onChange={(event: ChangeEvent<HTMLInputElement>) =>
          updateValue({ line2: event.target.value })
        }
        optional
      />
      <TextField
        id={`${id}City`}
        label={t("address:fields.address.cityTitle")}
        optional
      />
      <TextField
        id={`${id}State`}
        label={t("address:fields.address.stateTitle")}
      />
      <TextField
        id={`${id}Zip`}
        label={t("address:fields.address.zipTitle")}
        optional
      />
    </Fieldset>
  );
}

export default AddressFields;
