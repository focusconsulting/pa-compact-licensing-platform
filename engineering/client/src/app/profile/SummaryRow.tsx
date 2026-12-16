import Link from "next/link";
import { ReactNode } from "react";

export interface SummaryRowProps {
  label: string;
  value: ReactNode;
  /** A line under the value. */
  hint?: string;
  /** Where the link beside the value goes. */
  linkHref?: string;
  linkLabel?: string;
}

/** One detail in a profile list: its label, its value, and a link beside it, such as "Change". It must be inside a `dl`. */
export default function SummaryRow({
  label,
  value,
  hint,
  linkHref,
  linkLabel,
}: SummaryRowProps) {
  return (
    <div className="grid-row grid-gap-2 border-bottom-1px border-base-lighter padding-y-2">
      <dt className="grid-col-12 tablet:grid-col-4 text-bold">{label}</dt>
      <dd className="grid-col-12 tablet:grid-col-6 margin-0">
        {value}
        {hint && <span className="display-block usa-hint">{hint}</span>}
      </dd>
      {linkHref && (
        <dd className="grid-col-12 tablet:grid-col-2 margin-0 tablet:text-right">
          <Link className="usa-link" href={linkHref}>
            {linkLabel} <span className="usa-sr-only">{label}</span>
          </Link>
        </dd>
      )}
    </div>
  );
}
