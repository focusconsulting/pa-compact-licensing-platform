import { Metadata } from "next";

// The page itself is a client component, which cannot export metadata.
export const metadata: Metadata = { title: "Application" };

/** Layout for the page where staff review one application; exists only to set the page title. */
export default function ApplicationCaseLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return children;
}
