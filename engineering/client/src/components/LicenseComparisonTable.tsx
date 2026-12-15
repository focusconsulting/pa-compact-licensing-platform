import { Icon, Table } from "@trussworks/react-uswds";
import { ReactNode } from "react";

export interface ComparedItem {
  /** What is compared, such as "License expiration date". */
  label: string;
  /** What the PA gave. */
  provided: ReactNode;
  /** What the record holds. */
  onRecord: ReactNode;
  matches: boolean;
}

export interface LicenseComparisonTableProps {
  /** The table's name for screen readers. */
  caption: string;
  headers: { item: string; provided: string; onRecord: string; match: string };
  items: ComparedItem[];
  /** The words for a match and for no match, such as "Yes" and "No". */
  matchLabels: { yes: string; no: string };
}

/**
 * What a PA gave for their license beside what a record holds, one row for each item, with
 * whether the two agree. The API decides whether they agree; this only shows it.
 */
export default function LicenseComparisonTable({
  caption,
  headers,
  items,
  matchLabels,
}: LicenseComparisonTableProps) {
  return (
    <Table
      bordered
      fullWidth
      scrollable
      caption={<span className="usa-sr-only">{caption}</span>}
    >
      <thead>
        <tr>
          <th scope="col">{headers.item}</th>
          <th scope="col">{headers.provided}</th>
          <th scope="col">{headers.onRecord}</th>
          <th scope="col">{headers.match}</th>
        </tr>
      </thead>
      <tbody>
        {items.map((item) => (
          <tr key={item.label}>
            <th scope="row" className="bg-white text-normal">
              {item.label}
            </th>
            <td>{item.provided}</td>
            <td>{item.onRecord}</td>
            <td>
              <span className="display-flex flex-align-center">
                {item.matches ? (
                  <Icon.CheckCircle
                    aria-hidden="true"
                    className="margin-right-05"
                  />
                ) : (
                  <Icon.Cancel aria-hidden="true" className="margin-right-05" />
                )}
                {item.matches ? matchLabels.yes : matchLabels.no}
              </span>
            </td>
          </tr>
        ))}
      </tbody>
    </Table>
  );
}
