import { Metadata } from "next";

import privileges from "src/i18n/en/privileges.json";

export const metadata: Metadata = { title: privileges.pageTitle };

/** Sets the page title for applying for privileges. */
export default function PrivilegesLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return children;
}
