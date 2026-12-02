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
 * What to fix before a form can go on, each item linking to its input (B2e, B6e).
 * It takes focus when what it lists changes, so the PA starts from the list.
 */
export default function ErrorSummary({ heading, items }: ErrorSummaryProps) {
  const ref = useRef<HTMLDivElement>(null);
  const listed = items.map((item) => item.id).join(" ");

  useEffect(() => {
    ref.current?.focus();
  }, [listed]);

  const go = (event: MouseEvent, id: string) => {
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
                onClick={(event) => go(event, item.id)}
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
