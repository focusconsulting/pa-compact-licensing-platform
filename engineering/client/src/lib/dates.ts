const DATE_WITHOUT_TIME = /^\d{4}-\d{2}-\d{2}$/;

/**
 * Formats an ISO date or timestamp for display, as in "Oct 20, 2026". A date
 * with no time is shown as that calendar day wherever the reader is; a
 * timestamp is shown as the day it falls on in the reader's time zone.
 */
export function formatDate(
  isoDateOrTimestamp: string,
  locale = "en-US",
): string {
  return new Intl.DateTimeFormat(locale, {
    month: "short",
    day: "numeric",
    year: "numeric",
    timeZone: DATE_WITHOUT_TIME.test(isoDateOrTimestamp) ? "UTC" : undefined,
  }).format(new Date(isoDateOrTimestamp));
}

/** Whether a YYYY-MM-DD value is a day that exists, so not February 31 or a two-digit year. */
export function isRealDate(value: string): boolean {
  if (!DATE_WITHOUT_TIME.test(value)) return false;
  const date = new Date(`${value}T00:00:00Z`);
  // An impossible day such as 99 gives no date at all; one such as February 31 moves into March.
  return !Number.isNaN(date.getTime()) && date.toISOString().startsWith(value);
}
