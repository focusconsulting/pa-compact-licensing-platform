import type { components } from "src/api/schema";
import { publicApi } from "src/lib/api";

/** A PA who holds a privilege, as one row of the public lookup's results. */
export type HolderSummary = components["schemas"]["PrivilegeHolderSummary"];
/** A PA who holds a privilege, with each privilege, as the public lookup shows them. */
export type Holder = components["schemas"]["PrivilegeHolder"];
/** Which page of results a response is, and how many results there are in all. */
export type ResultsPage = components["schemas"]["Page"];

/** The two searches the public lookup accepts: a first and last name together, or a privilege number. */
export type Search =
  { first_name: string; last_name: string } | { privilege_number: string };

/** A failed public lookup. `status` is the HTTP status: 429 when the web firewall's rate limit was reached, and 404 when no such PA is listed. */
export class VerificationError extends Error {
  constructor(readonly status: number) {
    super(String(status));
  }
}

/** Loads one page of the PAs who hold a privilege and match the whole search. */
export async function searchHolders(search: Search, page: number) {
  const { data, response } = await publicApi.GET(
    "/api/public/privilege-holders",
    { params: { query: { ...search, page } } },
  );
  if (!data) throw new VerificationError(response.status);
  return data;
}

/** Loads one PA's public record: their name, state of qualifying license, and privileges. */
export async function loadHolder(holderId: string): Promise<Holder> {
  const { data, response } = await publicApi.GET(
    "/api/public/privilege-holders/{holder_id}",
    { params: { path: { holder_id: holderId } } },
  );
  if (!data) throw new VerificationError(response.status);
  return data.data;
}

/** A page address's query string, read one parameter at a time. */
type QueryParams = Pick<URLSearchParams, "get">;

/** Returns the search in a page address's query string, or null when the query string has neither a privilege number nor both names. */
export function searchFromQueryParams(params: QueryParams): Search | null {
  const privilegeNumber = params.get("privilege_number");
  const firstName = params.get("first_name");
  const lastName = params.get("last_name");
  if (privilegeNumber) return { privilege_number: privilegeNumber };
  if (firstName && lastName) {
    return { first_name: firstName, last_name: lastName };
  }
  return null;
}

/** Returns the page of results a page address asks for. The first page is returned when `page` is missing or is not a positive whole number. */
export function pageNumberFromQueryParams(params: QueryParams): number {
  const page = Number(params.get("page"));
  return Number.isInteger(page) && page > 0 ? page : 1;
}

/** Returns a search and its page of results as a query string. Keeping them in the page address lets results be linked to, reloaded, and returned to from a PA's page. */
export function searchToQueryString(search: Search, page = 1): string {
  const query = new URLSearchParams(search);
  if (page > 1) query.set("page", String(page));
  return query.toString();
}

/** Returns a PA's first name, last name, and suffix as one string. The suffix tells apart two PAs who share a name. */
export function fullName(
  holder: Pick<Holder, "first_name" | "last_name" | "name_suffix">,
): string {
  return [holder.first_name, holder.last_name, holder.name_suffix]
    .filter(Boolean)
    .join(" ");
}
