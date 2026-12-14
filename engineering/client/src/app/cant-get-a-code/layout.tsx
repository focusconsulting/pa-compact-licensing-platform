import { Metadata } from "next";

import login from "src/i18n/en/login.json";

// The page itself is a client component, which cannot export metadata.
export const metadata: Metadata = { title: login.cantGetACodePageTitle };

/** Layout for the help page for a lost sign-in code; exists only to set the page title. */
export default function CantGetACodeLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return children;
}
