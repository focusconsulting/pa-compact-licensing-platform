"use client";

import { Suspense } from "react";
import Link from "next/link";
import { useTranslation } from "react-i18next";

import SignInForm from "src/components/SignInForm";

/** The staff sign-in page. PAs sign in at `/pa/login`, on their own user pool. */
export default function LoginPage() {
  const { t } = useTranslation("login");
  return (
    // SignInForm reads the query string, so it is inside <Suspense>, as its own comment explains.
    <Suspense>
      <SignInForm entry="staff">
        <p className="margin-top-3">
          <Link href="/forgot-password?entry=staff">{t("forgotPassword")}</Link>
        </p>
      </SignInForm>
    </Suspense>
  );
}
