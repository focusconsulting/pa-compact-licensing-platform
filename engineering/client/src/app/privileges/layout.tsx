import { Metadata } from "next";

import privileges from "src/i18n/en/privileges.json";

// The pages themselves are client components, which cannot export metadata.
export const metadata: Metadata = { title: privileges.pageTitle };

/** Sets the page title for applying for privileges. */
export default function PrivilegesLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return children;
}
