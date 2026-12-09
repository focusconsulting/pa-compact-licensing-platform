import "src/styles/styles.scss";

import { Metadata } from "next";
import { AuthProvider } from "src/contexts/AuthContext";
import I18nProvider from "src/components/I18nProvider";
import AppShell from "src/components/AppShell";
import { CurrentUserProvider } from "src/contexts/CurrentUserContext";

export const metadata: Metadata = {
  title: {
    default: "PA Compact Data System",
    template: "%s | PA Compact Data System",
  },
  icons: [`${process.env.NEXT_PUBLIC_BASE_PATH ?? ""}/img/favicon.png`],
};

interface LayoutProps {
  children: React.ReactNode;
}

/** The layout around every page: it gives each page the translations and the signed-in user, and draws the header and footer around it. */
export default function RootLayout({ children }: LayoutProps) {
  return (
    <html lang="en">
      <body>
        <I18nProvider>
          <AuthProvider>
            <CurrentUserProvider>
              <AppShell>{children}</AppShell>
            </CurrentUserProvider>
          </AuthProvider>
        </I18nProvider>
      </body>
    </html>
  );
}
