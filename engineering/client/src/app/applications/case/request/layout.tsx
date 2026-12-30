import { Metadata } from "next";

import review from "src/i18n/en/review.json";

export const metadata: Metadata = { title: review.request.title };

/** Layout for the page where staff ask a PA for more information; exists only to set the page title. */
export default function RequestInformationLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return children;
}
