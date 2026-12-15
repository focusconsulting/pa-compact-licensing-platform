import { Metadata } from "next";

// The page itself is a client component, which cannot export metadata.
export const metadata: Metadata = { title: "Ask for more information" };

/** Layout for the page where staff ask a PA for more information; exists only to set the page title. */
export default function RequestInformationLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return children;
}
