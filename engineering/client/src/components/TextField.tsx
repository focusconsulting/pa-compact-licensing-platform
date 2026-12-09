import { Label, TextInput } from "@trussworks/react-uswds";
import { useTranslation } from "react-i18next";

import "src/styles/form.scss";
import { useFormContext } from "react-hook-form";
import React, { ChangeEventHandler, FormEventHandler } from "react";

export interface TextFieldProps {
  id: string;
  label: string;
  hint?: string;
  type?: "text" | "email" | "number" | "password" | "search" | "tel" | "url";
  optional?: boolean;
  /** Whether an optional field's label says so; off where the fieldset's legend already does. */
  showOptional?: boolean;
  disabled?: boolean;
  onBeforeInput?: FormEventHandler;
  pattern?: string;
  placeholder?: string;
  minLength?: number;
  maxLength?: number;
  inputRef?: React.RefObject<HTMLInputElement>;
  onChange?: ChangeEventHandler;
  value?: string;
}

/**
 * A labelled USWDS text input with an optional hint. Registers with the
 * surrounding form unless given its own `onChange` or `inputRef`.
 */
export function TextField({
  id,
  label,
  hint,
  type = "text",
  optional = false,
  showOptional = true,
  disabled = false,
  onBeforeInput,
  pattern,
  placeholder,
  minLength,
  maxLength,
  inputRef,
  onChange,
  value,
}: TextFieldProps) {
  const { t } = useTranslation("common");
  const register = useFormContext()?.register;

  // TODO: pass any other input props straight to `TextInput`, instead of naming each one here.
  return (
    <>
      <Label
        htmlFor={id}
        hint={optional && showOptional ? t("optionalText") : null}
        requiredMarker={!optional}
      >
        {label}
      </Label>
      {hint && (
        <span className="usa-hint" id={`${id}Hint`}>
          {hint}
        </span>
      )}
      <TextInput
        id={id}
        type={type}
        onBeforeInput={onBeforeInput}
        pattern={pattern}
        placeholder={placeholder}
        minLength={minLength}
        maxLength={maxLength}
        autoCorrect="off"
        autoCapitalize="on"
        required={!optional}
        disabled={disabled}
        value={value}
        {...(!inputRef && !onChange && register
          ? register(id, { required: !optional })
          : { name: id, inputRef, onChange })}
      />
    </>
  );
}

export default TextField;
