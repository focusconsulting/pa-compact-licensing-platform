import { Alert, AlertHeading } from "@trussworks/react-uswds";
import { MouseEvent, useEffect, useRef } from "react";

export interface ErrorSummaryItem {
  /** The id of the input to fix. */
  id: string;
  message: string;
}

export interface ErrorSummaryProps {
  heading: string;
  items: ErrorSummaryItem[];
}

/**
 * A list of what to fix before a form can be submitted. Each item links to
 * the input to fix. The list takes keyboard focus whenever its items change,
 * so that a screen reader reads it first.
 */
export default function ErrorSummary({ heading, items }: ErrorSummaryProps) {
  const ref = useRef<HTMLDivElement>(null);
  const listedInputIds = items.map((item) => item.id).join(" ");

  useEffect(() => {
    ref.current?.focus();
  }, [listedInputIds]);

  const focusInput = (event: MouseEvent, id: string) => {
    event.preventDefault();
    document.getElementById(id)?.focus();
  };

  return (
    <div ref={ref} tabIndex={-1} className="margin-bottom-4">
      <Alert type="error" role="alert" className="margin-y-0">
        <AlertHeading level="h2">{heading}</AlertHeading>
        <ul className="usa-list margin-bottom-0">
          {items.map((item) => (
            <li key={item.id}>
              <a
                href={`#${item.id}`}
                className="usa-link"
                onClick={(event) => focusInput(event, item.id)}
              >
                {item.message}
              </a>
            </li>
          ))}
        </ul>
      </Alert>
    </div>
  );
}
