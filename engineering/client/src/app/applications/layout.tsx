import { Metadata } from "next";

import shell from "src/i18n/en/shell.json";

// The page itself is a client component, which cannot export metadata. The template is repeated
// here because a layout that sets a title stops the root layout's template from reaching the
// pages under it, which would lose the site's name from their titles.
export const metadata: Metadata = {
  title: {
    default: "Applications to review",
    template: shell.pageTitle.template,
  },
};

/** Layout for the pages where a state's staff review applications; exists only to set the page title. */
export default function ApplicationsLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return children;
}
