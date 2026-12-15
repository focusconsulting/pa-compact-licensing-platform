import { ComponentProps } from "react";
import {
  ErrorMessage,
  FormGroup,
  Label,
  TextInput,
} from "@trussworks/react-uswds";

export interface SignInFieldProps extends Omit<
  ComponentProps<typeof TextInput>,
  "id" | "name" | "type"
> {
  id: string;
  label: string;
  type?: "email" | "password" | "text";
  hint?: string;
  /** What to fix, shown under the label with the field marked in error. */
  error?: string | null;
}

/**
 * A labelled USWDS text input for the sign-in and password-reset forms, with
 * its hint and error message tied to it for screen readers. Any other input
 * attribute, such as `autoComplete`, is passed to the input.
 */
export default function SignInField({
  id,
  label,
  type = "text",
  hint,
  error,
  ...inputProps
}: SignInFieldProps) {
  const describedBy = [hint && `${id}-hint`, error && `${id}-error`]
    .filter(Boolean)
    .join(" ");
  return (
    <FormGroup error={Boolean(error)}>
      <Label htmlFor={id} error={Boolean(error)}>
        {label}
      </Label>
      {hint && (
        <span className="usa-hint" id={`${id}-hint`}>
          {hint}
        </span>
      )}
      {error && <ErrorMessage id={`${id}-error`}>{error}</ErrorMessage>}
      <TextInput
        id={id}
        name={id}
        type={type}
        required
        validationStatus={error ? "error" : undefined}
        aria-describedby={describedBy || undefined}
        {...inputProps}
      />
    </FormGroup>
  );
}
