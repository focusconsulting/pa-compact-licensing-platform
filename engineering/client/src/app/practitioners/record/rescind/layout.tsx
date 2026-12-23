import { Metadata } from "next";

// The page itself is a client component, which cannot export metadata.
export const metadata: Metadata = { title: "Rescind eligibility" };

/** Layout for the page where staff rescind a PA's eligibility; exists only to set the page title. */
export default function RescindEligibilityLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return children;
}
