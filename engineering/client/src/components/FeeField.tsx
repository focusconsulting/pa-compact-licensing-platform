import {
  InputGroup,
  InputPrefix,
  Label,
  TextInput,
} from "@trussworks/react-uswds";
import { useFormContext } from "react-hook-form";
import { useTranslation } from "react-i18next";

export interface FeeFieldProps {
  id: string;
  label: string;
  hint: string;
  /** What to fix, shown under the label with the field marked in error. */
  error?: string;
  /** Leaves off the required marker, for a fee that may be left empty. */
  optional?: boolean;
}

/** An amount in dollars, shown with a "$" before it. Registers with the surrounding form. */
export default function FeeField({
  id,
  label,
  hint,
  error,
  optional = false,
}: FeeFieldProps) {
  const { t } = useTranslation("common");
  const { ref, ...field } = useFormContext().register(id);
  const describedBy = [`${id}Hint`, error && `${id}Error`]
    .filter(Boolean)
    .join(" ");
  return (
    <div className={error ? "usa-form-group usa-form-group--error" : undefined}>
      <Label htmlFor={id} requiredMarker={!optional} error={Boolean(error)}>
        {label}
      </Label>
      <span className="usa-hint" id={`${id}Hint`}>
        {hint}
      </span>
      {error && (
        <span className="usa-error-message" id={`${id}Error`}>
          {error}
        </span>
      )}
      <InputGroup error={Boolean(error)}>
        <InputPrefix>{t("dollarSign")}</InputPrefix>
        <TextInput
          id={id}
          type="text"
          inputMode="decimal"
          required={!optional}
          aria-describedby={describedBy}
          inputRef={ref}
          {...field}
        />
      </InputGroup>
    </div>
  );
}
