"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useTranslation } from "react-i18next";

import PageHeading from "src/components/PageHeading";
import { type SignInEntry, lastSignInEntry, SIGN_IN_PATHS } from "src/lib/auth";

/**
 * Help for someone whose authenticator app is lost: where the sign-in code
 * comes from, whom to contact, and what happens after. An administrator resets
 * the code once they have checked who the person is. `{contact}` is kept
 * as written until the Commission names who that is.
 */
export default function CantGetACodePage() {
  const { t } = useTranslation("login");
  // Read once the page is in the browser: the page is built ahead of time, where there is no
  // last sign-in to read.
  const [entry, setEntry] = useState<SignInEntry>("staff");
  useEffect(() => setEntry(lastSignInEntry()), []);
  return (
    <div className="usa-section">
      <div className="grid-container">
        <div className="grid-row">
          <div className="grid-col-12 tablet:grid-col-8 desktop:grid-col-6">
            <PageHeading
              title={t("cantGetACode.heading")}
              intro={t("cantGetACode.whereFrom")}
            />
            <h2>{t("cantGetACode.whoToContactHeading")}</h2>
            <p>{t("cantGetACode.whoToContact")}</p>
            <h2>{t("cantGetACode.whatNextHeading")}</h2>
            <p>{t("cantGetACode.whatNext")}</p>
            <p className="margin-top-3">
              <Link href={SIGN_IN_PATHS[entry]}>
                {t("cantGetACode.backToSignIn")}
              </Link>
            </p>
          </div>
        </div>
      </div>
    </div>
  );
}
