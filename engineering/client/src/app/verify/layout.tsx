import { Metadata } from "next";

import verify from "src/i18n/en/verify.json";

export const metadata: Metadata = { title: verify.pageTitle };

/** Layout for public verification; exists only to set the page title. */
export default function VerifyLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return children;
}
