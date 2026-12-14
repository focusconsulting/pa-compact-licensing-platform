"use client";

import {
  Card,
  CardBody,
  CardFooter,
  CardGroup,
  CardHeader,
} from "@trussworks/react-uswds";
import Link from "next/link";
import { useTranslation } from "react-i18next";

import PageHeading from "src/components/PageHeading";
import { useCurrentUser } from "src/contexts/CurrentUserContext";
import { SIGN_IN_PATHS } from "src/lib/auth";
import { portalFor, type Portal } from "src/lib/navigation";

const HOME_CARDS = ["pa", "staff", "lookup"] as const;
type HomeCard = (typeof HOME_CARDS)[number];

/** The card that leads to the visitor's own dashboard. The lookup card is nobody's own. */
function ownCardFor(portal: Portal | null): HomeCard | null {
  if (portal === "pa") return "pa";
  return portal ? "staff" : null;
}

/**
 * The home page: one card each for PAs, for staff, and for anyone looking up
 * a privilege. The page is shown at once, as a signed-out visitor sees it.
 * When the visitor turns out to be signed in, their own card changes to lead
 * to their dashboard.
 */
export default function Home() {
  const { t } = useTranslation("home");
  const { user } = useCurrentUser();
  const ownCard = ownCardFor(user ? portalFor(user.permissions) : null);

  const cardHref = (card: HomeCard) => {
    if (card === "lookup") return "/verify";
    if (card === ownCard) return "/dashboard";
    return card === "pa" ? "/pa/create-account" : SIGN_IN_PATHS.staff;
  };

  return (
    <div className="usa-section">
      <div className="grid-container">
        <PageHeading title={t("title")} intro={t("intro")} />
        <CardGroup className="margin-top-4 portal-cards">
          {HOME_CARDS.map((card) => (
            <Card key={card} gridLayout={{ desktop: { col: 4 } }}>
              <CardHeader>
                <h2 className="usa-card__heading">{t(`${card}.title`)}</h2>
              </CardHeader>
              <CardBody>
                <p>{t(`${card}.text`)}</p>
              </CardBody>
              <CardFooter>
                <Link className="usa-button" href={cardHref(card)}>
                  {card === ownCard ? t("dashboard") : t(`${card}.action`)}
                </Link>
              </CardFooter>
            </Card>
          ))}
        </CardGroup>
      </div>
    </div>
  );
}
