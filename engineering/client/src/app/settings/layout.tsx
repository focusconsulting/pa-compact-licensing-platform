import { Metadata } from "next";

// The page itself is a client component, which cannot export metadata.
export const metadata: Metadata = { title: "Settings" };

/** Layout for settings; exists only to set the page title. */
export default function SettingsLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return children;
}
