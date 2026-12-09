import { Metadata } from "next";

import verify from "src/i18n/en/verify.json";

// The page itself is a client component, which cannot export metadata. The PA's
// name is known only once the page has loaded them, so the title names the page.
export const metadata: Metadata = { title: verify.holder.pageTitle };

/** Layout for a PA's public page; exists only to set the page title. */
export default function PractitionerLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return children;
}
