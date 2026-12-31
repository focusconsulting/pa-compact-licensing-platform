import {
  InputGroup,
  InputPrefix,
  Label,
  TextInput,
} from "@trussworks/react-uswds";
import { useFormContext } from "react-hook-form";

export interface FeeFieldProps {
  /** The input's ID, and the name the surrounding form keeps the typed amount under. */
  id: string;
  /** The label above the field, which says whose fee it is. */
  label: string;
  /** What the fee is for, shown under the label. */
  hint: string;
  /** What to fix, shown under the label with the field marked in error. */
  error?: string;
  /** Leaves off the required marker, for a fee that may be left empty. */
  optional?: boolean;
}

/**
 * A text field for an amount in dollars, with a "$" before it. It must be inside a react-hook-form
 * `FormProvider`: that form holds what is typed, as text, under the field's `id`.
 */
export default function FeeField({
  id,
  label,
  hint,
  error,
  optional = false,
}: FeeFieldProps) {
  const { ref, ...field } = useFormContext().register(id);
  const hintAndErrorIds = [`${id}Hint`, error && `${id}Error`]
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
        <InputPrefix>$</InputPrefix>
        <TextInput
          id={id}
          type="text"
          inputMode="decimal"
          required={!optional}
          aria-describedby={hintAndErrorIds}
          inputRef={ref}
          {...field}
        />
      </InputGroup>
    </div>
  );
}
