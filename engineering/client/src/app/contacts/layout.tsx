import { Metadata } from "next";

// The page itself is a client component, which cannot export metadata.
export const metadata: Metadata = { title: "State contacts" };

/** Layout for the state contacts directory; exists only to set the page title. */
export default function ContactsLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return children;
}
