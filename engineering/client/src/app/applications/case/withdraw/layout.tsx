import { Metadata } from "next";

// The page itself is a client component, which cannot export metadata.
export const metadata: Metadata = { title: "Withdraw application" };

/** Layout for the page where staff confirm withdrawing an application; exists only to set the page title. */
export default function WithdrawApplicationLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return children;
}
