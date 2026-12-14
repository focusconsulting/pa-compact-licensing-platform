import { Metadata } from "next";

import login from "src/i18n/en/login.json";

// The page itself is a client component, which cannot export metadata.
export const metadata: Metadata = { title: login.forgotPasswordPageTitle };

/** Layout for the password reset route; exists only to set the page title. */
export default function ForgotPasswordLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return children;
}
