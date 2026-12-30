import { Metadata } from "next";

import settings from "src/i18n/en/settings.json";

export const metadata: Metadata = { title: settings.contacts.title };

/** Layout for the state contacts directory; exists only to set the page title. */
export default function ContactsLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return children;
}
