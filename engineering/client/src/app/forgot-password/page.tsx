"use client";

import { Suspense, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Alert, AlertText, Button, Form } from "@trussworks/react-uswds";
import { useTranslation } from "react-i18next";

import PageHeading from "src/components/PageHeading";
import SignInField from "src/components/SignInField";
import { codeErrorKey, type LoginErrorKey } from "src/components/SignInSteps";
import {
  cognitoErrorCode,
  confirmPasswordReset,
  type Entry,
  SIGN_IN_PATHS,
  startPasswordReset,
} from "src/lib/auth";

/** Which field a refused reset was about, and the message for it. */
type ResetError = {
  field: "email" | "code" | "newPassword";
  key: LoginErrorKey;
};

function resetErrorFor(error: unknown): ResetError {
  if (cognitoErrorCode(error) === "InvalidPasswordException") {
    return { field: "newPassword", key: "error.passwordRejected" };
  }
  return { field: "code", key: codeErrorKey(error) };
}

function sendErrorKey(error: unknown): LoginErrorKey {
  return cognitoErrorCode(error) === "LimitExceededException"
    ? "error.tooManyAttempts"
    : "error.sendCodeFailed";
}

/**
 * Resetting a forgotten password: the email address, then the emailed code and
 * a new password, then the entry's sign-in page, which says the password was
 * changed. `?entry=pa` resets a PA's password; anything else, a staff
 * member's. The page answers the same whether or not the email has an
 * account.
 */
function ForgotPassword() {
  const { t } = useTranslation("login");
  const router = useRouter();
  const entry: Entry = useSearchParams().get("entry") === "pa" ? "pa" : "staff";

  const [email, setEmail] = useState("");
  const [codeSent, setCodeSent] = useState(false);
  const [code, setCode] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [error, setError] = useState<ResetError | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  async function submit(
    action: () => Promise<void>,
    errorFor: (caught: unknown) => ResetError,
  ) {
    setError(null);
    setIsSubmitting(true);
    try {
      await action();
    } catch (caught: unknown) {
      setError(errorFor(caught));
    } finally {
      setIsSubmitting(false);
    }
  }

  const handleSendCode = (event: React.FormEvent) => {
    event.preventDefault();
    return submit(
      async () => {
        await startPasswordReset(entry, email);
        setCodeSent(true);
      },
      (caught) => ({ field: "email", key: sendErrorKey(caught) }),
    );
  };

  const handleSetPassword = (event: React.FormEvent) => {
    event.preventDefault();
    if (newPassword !== confirmPassword) {
      setError({ field: "newPassword", key: "error.passwordsDoNotMatch" });
      return undefined;
    }
    return submit(async () => {
      await confirmPasswordReset(entry, email, code, newPassword);
      router.push(`${SIGN_IN_PATHS[entry]}?passwordChanged=1`);
    }, resetErrorFor);
  };

  const errorOn = (field: ResetError["field"]) =>
    error?.field === field ? t(error.key) : null;

  return (
    <div className="usa-section">
      <div className="grid-container">
        <div className="grid-row">
          <div className="grid-col-12 tablet:grid-col-8 desktop:grid-col-6">
            {codeSent ? (
              <>
                <PageHeading title={t("reset.setHeading")} />
                <Alert type="info" slim className="margin-bottom-3">
                  <AlertText>{t("reset.codeSent", { email })}</AlertText>
                </Alert>
                <Form onSubmit={handleSetPassword}>
                  <SignInField
                    id="reset-code"
                    label={t("reset.code")}
                    hint={t("reset.codeHint")}
                    inputMode="numeric"
                    autoComplete="one-time-code"
                    value={code}
                    onChange={(event) => setCode(event.target.value)}
                    error={errorOn("code")}
                  />
                  <SignInField
                    id="new-password"
                    type="password"
                    autoComplete="new-password"
                    label={t("newPassword.newPassword")}
                    hint={t("passwordHint")}
                    value={newPassword}
                    onChange={(event) => setNewPassword(event.target.value)}
                    error={errorOn("newPassword")}
                  />
                  <SignInField
                    id="confirm-password"
                    type="password"
                    autoComplete="new-password"
                    label={t("newPassword.confirmPassword")}
                    value={confirmPassword}
                    onChange={(event) => setConfirmPassword(event.target.value)}
                  />
                  <Button
                    type="submit"
                    className="margin-top-3"
                    disabled={isSubmitting}
                  >
                    {isSubmitting
                      ? t("newPassword.submitting")
                      : t("newPassword.submit")}
                  </Button>
                </Form>
              </>
            ) : (
              <>
                <PageHeading
                  title={t("reset.heading")}
                  intro={t("reset.intro")}
                />
                <Form onSubmit={handleSendCode}>
                  <SignInField
                    id="email"
                    type="email"
                    autoComplete="username"
                    label={t("signIn.email")}
                    value={email}
                    onChange={(event) => setEmail(event.target.value)}
                    error={errorOn("email")}
                  />
                  <Button
                    type="submit"
                    className="margin-top-3"
                    disabled={isSubmitting}
                  >
                    {isSubmitting ? t("reset.submitting") : t("reset.submit")}
                  </Button>
                </Form>
              </>
            )}
            <p className="margin-top-3">
              <Link href={SIGN_IN_PATHS[entry]}>{t("reset.backToSignIn")}</Link>
            </p>
          </div>
        </div>
      </div>
    </div>
  );
}

/** The password reset page. */
export default function ForgotPasswordPage() {
  return (
    // ForgotPassword reads the query string, so a statically built page must wrap it in <Suspense>.
    <Suspense>
      <ForgotPassword />
    </Suspense>
  );
}
