import {
  InputGroup,
  InputPrefix,
  Label,
  TextInput,
} from "@trussworks/react-uswds";
import { useFormContext } from "react-hook-form";

export interface FeeFieldProps {
  id: string;
  label: string;
  hint: string;
  /** What to fix, shown under the label with the field marked in error. */
  error?: string;
}

/** A required amount in dollars, with a "$" before it as the wireframes draw it. Registers with the surrounding form. */
export default function FeeField({ id, label, hint, error }: FeeFieldProps) {
  const { ref, ...field } = useFormContext().register(id);
  const describedBy = [`${id}Hint`, error && `${id}Error`]
    .filter(Boolean)
    .join(" ");
  return (
    <div className={error ? "usa-form-group usa-form-group--error" : undefined}>
      <Label htmlFor={id} requiredMarker error={Boolean(error)}>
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
          required
          aria-describedby={describedBy}
          inputRef={ref}
          {...field}
        />
      </InputGroup>
    </div>
  );
}
