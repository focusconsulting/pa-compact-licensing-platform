import { Metadata } from "next";

import profile from "src/i18n/en/profile.json";

export const metadata: Metadata = { title: profile.title };

/** Layout for the profile pages; exists only to set the page title. */
export default function ProfileLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return children;
}
