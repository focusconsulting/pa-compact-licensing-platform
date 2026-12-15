import { Metadata } from "next";

import shell from "src/i18n/en/shell.json";

// The page itself is a client component, which cannot export metadata. The template is repeated
// for the pages under this one, as `src/app/applications/layout.tsx` explains.
export const metadata: Metadata = {
  title: { default: "Application", template: shell.pageTitle.template },
};

/** Layout for the page where staff review one application; exists only to set the page title. */
export default function ApplicationCaseLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return children;
}
