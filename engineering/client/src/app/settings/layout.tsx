import { Metadata } from "next";

import settings from "src/i18n/en/settings.json";

export const metadata: Metadata = { title: settings.title };

/** Layout for settings; exists only to set the page title. */
export default function SettingsLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return children;
}
