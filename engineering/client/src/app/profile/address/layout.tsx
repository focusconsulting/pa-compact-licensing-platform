import { Metadata } from "next";

import profile from "src/i18n/en/profile.json";

export const metadata: Metadata = { title: profile.addressTitle };

/** Layout for the address change; exists only to set the page title. */
export default function AddressLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return children;
}
