import { Metadata } from "next";

import review from "src/i18n/en/review.json";

export const metadata: Metadata = { title: review.record.title };

/** Layout for a PA's record; exists only to set the page title. */
export default function PractitionerRecordLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return children;
}
