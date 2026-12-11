import { ReactNode } from "react";
import { Table } from "@trussworks/react-uswds";

export interface Column<T> {
  key: string;
  header: ReactNode;
  cell: (row: T) => ReactNode;
}

export interface DataTableProps<T> {
  columns: Column<T>[];
  rows: T[];
  rowKey: (row: T) => string;
  /** The table's name for screen readers; the heading above it already shows it on screen. */
  caption: string;
}

/**
 * A bordered USWDS table with one row for each record. The first column's cell is the row's
 * header, so that a screen reader names the record with each of the row's cells. It is styled
 * to look like the other cells.
 */
export default function DataTable<T>({
  columns,
  rows,
  rowKey,
  caption,
}: DataTableProps<T>) {
  const [first, ...rest] = columns;
  return (
    <Table
      bordered
      fullWidth
      scrollable
      caption={<span className="usa-sr-only">{caption}</span>}
    >
      <thead>
        <tr>
          {columns.map((column) => (
            <th key={column.key} scope="col">
              {column.header}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => (
          <tr key={rowKey(row)}>
            <th scope="row" className="bg-white text-normal">
              {first.cell(row)}
            </th>
            {rest.map((column) => (
              <td key={column.key}>{column.cell(row)}</td>
            ))}
          </tr>
        ))}
      </tbody>
    </Table>
  );
}
