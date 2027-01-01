import { Metadata } from "next";

import profile from "src/i18n/en/profile.json";

export const metadata: Metadata = { title: profile.phoneTitle };

/** Layout for the phone change; exists only to set the page title. */
export default function PhoneLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return children;
}
