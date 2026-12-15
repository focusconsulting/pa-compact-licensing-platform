import { ReactNode } from "react";

export interface SummaryRowProps {
  label: string;
  value: ReactNode;
  /** A line under the value, such as when a state verified it. */
  hint?: string;
}

/** One detail in a profile list: its label and its value. It must be inside a `dl`. */
export default function SummaryRow({ label, value, hint }: SummaryRowProps) {
  return (
    <div className="grid-row grid-gap-2 border-bottom-1px border-base-lighter padding-y-2">
      <dt className="grid-col-12 tablet:grid-col-4 text-bold">{label}</dt>
      <dd className="grid-col-12 tablet:grid-col-6 margin-0">
        {value}
        {hint && <span className="display-block usa-hint">{hint}</span>}
      </dd>
    </div>
  );
}
