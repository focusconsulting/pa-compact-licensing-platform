import { Metadata } from "next";

import review from "src/i18n/en/review.json";

export const metadata: Metadata = { title: review.decided.title };

/** Layout for the list of decided applications; exists only to set the page title. */
export default function DecidedApplicationsLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return children;
}
