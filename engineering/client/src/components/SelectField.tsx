import { Label, Select } from "@trussworks/react-uswds";

import "src/styles/form.scss";
import { useFormContext } from "react-hook-form";
import React, { FormEventHandler } from "react";

export interface SelectFieldProps {
  id?: string;
  label?: string;
  hint?: string;
  /** Each option as `[value, label]`. */
  options?: string[][];
  inputRef?: React.RefObject<HTMLSelectElement | null>;
  onChange?: FormEventHandler;
  defaultValue?: string;
  placeholder?: string;
  required?: boolean;
  /** Shows each option as "value - label". */
  showValuesInLabels?: boolean;
}

/**
 * A labelled USWDS select of `[value, label]` options, with an optional hint. Registers with the
 * surrounding form unless given its own `onChange` or `inputRef`.
 */
export function SelectField({
  id,
  label,
  hint,
  options,
  inputRef,
  onChange,
  defaultValue,
  placeholder = "- Select -",
  required = false,
  showValuesInLabels = false,
}: SelectFieldProps) {
  const emptyToNull = (value: string) => (value === "" ? null : value);
  const register = useFormContext()?.register;
  const registration =
    !onChange && !inputRef && id && register
      ? register(id, { required, setValueAs: emptyToNull })
      : null;

  const optionElements = options?.map(([key, value]) => (
    <option value={key} key={key}>
      {showValuesInLabels ? [key, value].join(" - ") : value}
    </option>
  ));

  return (
    <>
      {label && (
        <Label htmlFor={id ?? ""} requiredMarker={required}>
          {label}
        </Label>
      )}
      {hint && (
        <span className="usa-hint" id={`${id}Hint`}>
          {hint}
        </span>
      )}
      <Select
        id={id ?? ""}
        aria-describedby={hint ? `${id}Hint` : undefined}
        defaultValue={defaultValue ?? ""}
        name={registration?.name ?? id ?? ""}
        required={required}
        inputRef={
          (inputRef ?? registration?.ref) as
            React.RefObject<HTMLSelectElement> | undefined
        }
        onBlur={registration?.onBlur}
        onChange={onChange ?? registration?.onChange}
      >
        {/* TODO: select the placeholder by default, and do not count it as an answer. */}
        <option hidden={required} disabled={required} key={null} value="">
          {placeholder}
        </option>
        {optionElements}
      </Select>
    </>
  );
}

export default SelectField;
