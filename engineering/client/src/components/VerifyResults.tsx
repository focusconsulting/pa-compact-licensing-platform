import { Pagination } from "@trussworks/react-uswds";
import type { TFunction } from "i18next";
import Link from "next/link";
import { useTranslation } from "react-i18next";

import DataTable, { type Column } from "src/components/DataTable";
import EmptyState from "src/components/EmptyState";
import {
  fullName,
  searchToQueryString,
  type HolderSummary,
  type ResultsPage,
  type Search,
} from "src/lib/verification";

/**
 * Returns the results table's columns. `searchQueryString` is the search and page of results being
 * shown; each PA's link carries it, so that their page can link back to these results.
 */
function resultColumns(
  t: TFunction<"verify">,
  searchQueryString: string,
): Column<HolderSummary>[] {
  return [
    {
      key: "name",
      header: t("results.name"),
      cell: (holder) => (
        <Link
          className="usa-link"
          href={`/verify/practitioner?id=${holder.id}&${searchQueryString}`}
        >
          {fullName(holder)}
        </Link>
      ),
    },
    {
      key: "license",
      header: t("results.license"),
      cell: (holder) => holder.state_of_qualifying_license.name,
    },
    {
      key: "privileges",
      header: t("results.privileges"),
      cell: (holder) =>
        holder.privilege_states.map((state) => state.name).join(", "),
    },
  ];
}

export interface VerifyResultsProps {
  search: Search;
  holders: HolderSummary[];
  page: ResultsPage;
  onPage: (page: number) => void;
}

/**
 * The PAs a public search found, each linked to their page. When the search
 * found no one, it says so and repeats what was searched for. It follows
 * wireframe V2 in `engineering/docs/design/wireframe-kit.md`.
 */
export default function VerifyResults({
  search,
  holders,
  page,
  onPage,
}: VerifyResultsProps) {
  const { t } = useTranslation("verify");
  const totalPages = Math.ceil(page.total / page.size);

  return (
    <>
      <h2 className="margin-top-4">
        {t("results.heading", { count: page.total })}
      </h2>
      {holders.length === 0 ? (
        <EmptyState>
          {"privilege_number" in search
            ? t("results.noneByNumber", { number: search.privilege_number })
            : t("results.noneByName", {
                name: `${search.first_name} ${search.last_name}`,
              })}
        </EmptyState>
      ) : (
        <DataTable
          caption={t("results.caption")}
          columns={resultColumns(t, searchToQueryString(search, page.number))}
          rows={holders}
          rowKey={(holder) => holder.id}
        />
      )}
      {totalPages > 1 && (
        <Pagination
          aria-label={t("results.pages")}
          pathname="/verify"
          currentPage={page.number}
          totalPages={totalPages}
          onClickNext={() => onPage(page.number + 1)}
          onClickPrevious={() => onPage(page.number - 1)}
          onClickPageNumber={(_, number) => onPage(number)}
        />
      )}
    </>
  );
}
