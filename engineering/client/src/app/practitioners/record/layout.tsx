import { Metadata } from "next";

// The page itself is a client component, which cannot export metadata.
export const metadata: Metadata = { title: "PA record" };

/** Layout for a PA's record; exists only to set the page title. */
export default function PractitionerRecordLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return children;
}
