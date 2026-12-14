import { Metadata } from "next";

import dashboard from "src/i18n/en/dashboard.json";

// The page itself is a client component, which cannot export metadata.
export const metadata: Metadata = { title: dashboard.pageTitle };

/** Layout for the dashboard; exists only to set the page title. */
export default function DashboardLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return children;
}
