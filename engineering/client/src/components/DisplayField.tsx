import { Label } from "@trussworks/react-uswds";

import "src/styles/form.scss";
import { useFormContext } from "react-hook-form";

export interface DisplayFieldProps {
  id: string;
  label: string;
  value?: string;
  hint?: string;
  labelClassName?: string;
  asCurrentDateInput?: boolean;
}

// TODO: format these dates with one helper shared with `src/lib/dates.ts`.
/** Returns today's date twice: as the form stores it (YYYY-MM-DD), and as the field shows it (MM/DD/YYYY). */
function todayAsStoredAndShown() {
  const today = new Date();
  const year = today.getFullYear();
  const month = (today.getMonth() + 1).toString().padStart(2, "0");
  const day = today.getDate().toString().padStart(2, "0");
  const storedValue = `${year}-${month}-${day}`;
  const shownValue = `${month}/${day}/${year}`;

  return [storedValue, shownValue];
}

/** Returns a date the form stores (YYYY-MM-DD) twice: unchanged, and as the field shows it (MM/DD/YYYY). */
function storedDateAsStoredAndShown(storedDate: string) {
  const [year, month, day] = storedDate.split("-");
  const storedValue = `${year}-${month}-${day}`;
  const shownValue = `${month}/${day}/${year}`;

  return [storedValue, shownValue];
}

/**
 * A labelled value the user cannot change. With `asCurrentDateInput`, it shows
 * the date the form holds for the field as MM/DD/YYYY, and sets the form's
 * value to today when it holds none.
 */
function DisplayField({
  id,
  label,
  value,
  hint,
  labelClassName,
  asCurrentDateInput = false,
}: DisplayFieldProps) {
  const form = useFormContext();
  let displayValue = value;
  if (asCurrentDateInput) {
    const storedDate: string | null = form?.getValues(id) as string | null;
    const [storedValue, shownValue] = storedDate
      ? storedDateAsStoredAndShown(storedDate)
      : todayAsStoredAndShown();
    displayValue = shownValue;
    if (!storedDate) form?.setValue(id, storedValue);
  }

  return (
    <>
      <Label htmlFor={id} className={labelClassName ?? "card-entry-heading"}>
        {label}
      </Label>
      {hint && (
        <span className="usa-hint" id={`${id}Hint`}>
          {hint}
        </span>
      )}
      <div id={id}>{displayValue}</div>
    </>
  );
}

export default DisplayField;
