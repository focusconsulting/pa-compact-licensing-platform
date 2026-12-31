import { Metadata } from "next";

import login from "src/i18n/en/login.json";

export const metadata: Metadata = { title: login.createAccountPageTitle };

/** Layout for the account creation route; exists only to set the page title. */
export default function CreateAccountLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return children;
}
