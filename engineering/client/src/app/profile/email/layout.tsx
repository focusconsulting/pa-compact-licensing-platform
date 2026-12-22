import { Metadata } from "next";

import profile from "src/i18n/en/profile.json";

// The page itself is a client component, which cannot export metadata.
export const metadata: Metadata = { title: profile.emailTitle };

/** Layout for the email change; exists only to set the page title. */
export default function EmailLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return children;
}
