"use client";

import { Suspense } from "react";
import Link from "next/link";
import { useTranslation } from "react-i18next";

import SignInForm from "src/components/SignInForm";

/** The PA sign-in page. Staff sign in at `/login`, because Cognito keeps staff accounts in a separate list from PA accounts. */
export default function PaLoginPage() {
  const { t } = useTranslation("login");
  return (
    // SignInForm reads the query string, so it is inside <Suspense>, as its own comment explains.
    <Suspense>
      <SignInForm entry="pa" eyebrow={t("signIn.paEyebrow")}>
        <p className="margin-top-3">
          <Link href="/forgot-password?entry=pa">{t("forgotPassword")}</Link>
        </p>
        <p>
          {t("signIn.noAccount")}{" "}
          <Link href="/pa/create-account">{t("signIn.createAccount")}</Link>
        </p>
      </SignInForm>
    </Suspense>
  );
}
