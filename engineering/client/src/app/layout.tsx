import "src/styles/styles.scss";

import { Metadata } from "next";
import { AuthProvider } from "src/contexts/AuthContext";
import I18nProvider from "src/components/I18nProvider";
import AppShell from "src/components/AppShell";
import IdleSignOut from "src/components/IdleSignOut";
import { CurrentUserProvider } from "src/contexts/CurrentUserContext";
import shell from "src/i18n/en/shell.json";

// Layouts read their page titles straight from the translation files. A title is written into
// the page when the site is built, where the `useTranslation` hook cannot run. A route whose
// page is a client component has a `layout.tsx` that exists only to set its title, because a
// client component cannot export metadata.
export const metadata: Metadata = {
  title: shell.pageTitle,
  icons: [`${process.env.NEXT_PUBLIC_BASE_PATH ?? ""}/img/favicon.png`],
};

interface LayoutProps {
  children: React.ReactNode;
}

/** The layout around every page: it gives each page the translations and the signed-in user, signs an idle user out, and draws the header and footer around it. */
export default function RootLayout({ children }: LayoutProps) {
  return (
    <html lang="en">
      <body>
        <I18nProvider>
          <AuthProvider>
            <CurrentUserProvider>
              <IdleSignOut />
              <AppShell>{children}</AppShell>
            </CurrentUserProvider>
          </AuthProvider>
        </I18nProvider>
      </body>
    </html>
  );
}
