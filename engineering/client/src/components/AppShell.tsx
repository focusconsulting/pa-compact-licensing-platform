"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useTranslation } from "react-i18next";
import {
  Button,
  ExtendedNav,
  Footer,
  Header,
  Identifier,
  IdentifierIdentity,
  IdentifierLink,
  IdentifierLinkItem,
  IdentifierLinks,
  IdentifierMasthead,
  NavMenuButton,
  Title,
} from "@trussworks/react-uswds";

import { useAuth } from "src/contexts/AuthContext";
import {
  useCurrentUser,
  type CurrentUser,
} from "src/contexts/CurrentUserContext";
import { navItemsFor, portalFor } from "src/lib/navigation";

/** The footer's links. Each opens the Commission's home page, because the Commission has not said which of its pages each should open. */
export const FOOTER_LINKS = {
  about: "https://www.pacompact.org/",
  accessibility: "https://www.pacompact.org/",
  privacy: "https://www.pacompact.org/",
} as const;

/** Returns whether the page being shown is the one a navigation link leads to, or a page under it. */
function isCurrentPage(href: string, pathname: string): boolean {
  return pathname.startsWith(href);
}

/** The user's name, or their email while they have no name, such as a PA who has not yet applied. */
function displayName(user: CurrentUser): string {
  const name = [user.given_name, user.family_name].filter(Boolean).join(" ");
  return name || user.email;
}

/**
 * The frame around every page: a link that skips to the page's content, the
 * header with the signed-in user's navigation links, the page, and the
 * footer. For a signed-out visitor the header shows only the logo.
 */
export default function AppShell({ children }: { children: React.ReactNode }) {
  const { t } = useTranslation("shell");
  const { signOut } = useAuth();
  const { user } = useCurrentUser();
  const pathname = usePathname();
  const router = useRouter();
  const [mobileNavExpanded, setMobileNavExpanded] = useState(false);
  const toggleMobileNav = () => setMobileNavExpanded((open) => !open);
  const signOutOnHomePage = useRef(false);

  // A page for signed-in users sends a signed-out visitor to the sign-in page. Signing out
  // should end on the home page (`/`) instead, so the user is taken there first and signed
  // out once they arrive.
  const goHomeAndSignOut = () => {
    if (pathname === "/") {
      void signOut();
    } else {
      signOutOnHomePage.current = true;
      router.push("/");
    }
  };
  useEffect(() => {
    if (signOutOnHomePage.current && pathname === "/") {
      signOutOnHomePage.current = false;
      void signOut();
    }
  }, [pathname, signOut]);

  const portal = user && portalFor(user.permissions);
  const userLabel =
    user && portal === "state"
      ? t("staffName", { name: displayName(user), state: user.state_code })
      : user && displayName(user);

  return (
    // The frame is a column at least as tall as the window, and the page takes the spare
    // height, so the footer stays at the bottom when the page is short.
    <div className="display-flex flex-column minh-viewport">
      <a className="usa-skipnav" href="#main-content">
        {t("skipLink")}
      </a>
      <Header extended showMobileOverlay={mobileNavExpanded}>
        <div className="usa-navbar">
          <Title>
            <Link href="/" className="display-inline-flex flex-align-center">
              <img
                src="/img/pa-compact-logo.png"
                alt={t("wordmark")}
                className="height-5 width-auto display-block"
              />
            </Link>
          </Title>
          {user && (
            <NavMenuButton onClick={toggleMobileNav} label={t("menu")} />
          )}
        </div>
        {user && (
          <ExtendedNav
            aria-label={t("primaryNav")}
            mobileExpanded={mobileNavExpanded}
            onToggleMobileNav={toggleMobileNav}
            primaryItems={navItemsFor(user.permissions).map((item) => (
              <Link
                key={item.key}
                href={item.href}
                className={`usa-nav__link${isCurrentPage(item.href, pathname) ? " usa-current" : ""}`}
                aria-current={
                  isCurrentPage(item.href, pathname) ? "page" : undefined
                }
              >
                <span>{t(`nav.${item.key}`)}</span>
              </Link>
            ))}
            secondaryItems={[
              portal === "pa" ? (
                <Link key="name" href="/profile">
                  {userLabel}
                </Link>
              ) : (
                <span key="name">{userLabel}</span>
              ),
              <Button
                key="signOut"
                type="button"
                unstyled
                onClick={goHomeAndSignOut}
              >
                {t("signOut")}
              </Button>,
            ]}
          />
        )}
      </Header>
      <main id="main-content" className="flex-1">
        {children}
      </main>
      <Footer
        size="slim"
        returnToTop={
          <div className="grid-container usa-footer__return-to-top">
            <a href="#top">{t("returnToTop")}</a>
          </div>
        }
        primary={null}
        secondary={
          <div className="grid-row grid-gap flex-align-center padding-y-2">
            <div className="grid-col-12 tablet:grid-col-4 margin-bottom-2 tablet:margin-bottom-0">
              <img
                src="/img/pa-compact-logo-stacked.png"
                alt={t("wordmark")}
                className="height-8 width-auto display-block"
              />
            </div>
            <div className="grid-col-12 tablet:grid-col-8">
              <p className="margin-0 font-body-sm">
                {t("footer.contactPrompt")}
                <a
                  className="usa-link"
                  href={`mailto:${t("footer.contactEmail")}`}
                >
                  {t("footer.contactEmail")}
                </a>
              </p>
            </div>
          </div>
        }
      />
      <Identifier>
        <IdentifierMasthead aria-label={t("identifier.label")}>
          <IdentifierIdentity domain={t("identifier.domain")}>
            {t("identifier.official")}
          </IdentifierIdentity>
        </IdentifierMasthead>
        <IdentifierLinks
          navProps={{ "aria-label": t("identifier.linksLabel") }}
        >
          {(["about", "accessibility", "privacy"] as const).map((key) => (
            <IdentifierLinkItem key={key}>
              <IdentifierLink
                href={FOOTER_LINKS[key]}
                className="usa-link--external"
              >
                {t(`identifier.${key}`)}
              </IdentifierLink>
            </IdentifierLinkItem>
          ))}
        </IdentifierLinks>
      </Identifier>
    </div>
  );
}
