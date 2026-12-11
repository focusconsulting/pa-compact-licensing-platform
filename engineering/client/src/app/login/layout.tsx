import { Metadata } from "next";

import login from "src/i18n/en/login.json";

// The page itself is a client component, which cannot export metadata.
export const metadata: Metadata = { title: login.pageTitle };

/** Layout for the sign-in route; exists only to set the page title. */
export default function LoginLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return children;
}
