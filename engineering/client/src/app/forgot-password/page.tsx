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
  type SignInEntry,
  SIGN_IN_PATHS,
  startPasswordReset,
} from "src/lib/auth";

/** Which field a refused reset was about, and the key of the message for it. */
type ResetError = {
  field: "email" | "code" | "newPassword";
  key: LoginErrorKey;
};

/** Returns the field and message key for `error`, which Cognito raised when it refused the code or the new password. */
function resetErrorForCognitoError(error: unknown): ResetError {
  if (cognitoErrorCode(error) === "InvalidPasswordException") {
    return { field: "newPassword", key: "error.passwordRejected" };
  }
  return { field: "code", key: codeErrorKey(error) };
}

/** Returns the key of the message for `error`, which Cognito raised when it was asked to email a reset code. */
function sendCodeErrorKey(error: unknown): LoginErrorKey {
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
  const entry: SignInEntry =
    useSearchParams().get("entry") === "pa" ? "pa" : "staff";

  const [email, setEmail] = useState("");
  const [codeSent, setCodeSent] = useState(false);
  const [code, setCode] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [error, setError] = useState<ResetError | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  /** Runs `action` with the button disabled. When it fails, shows the error that `errorFor` returns for what was raised. */
  async function runStepAndShowError(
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
    return runStepAndShowError(
      async () => {
        await startPasswordReset(entry, email);
        setCodeSent(true);
      },
      (caught) => ({ field: "email", key: sendCodeErrorKey(caught) }),
    );
  };

  const handleSetPassword = (event: React.FormEvent) => {
    event.preventDefault();
    if (newPassword !== confirmPassword) {
      setError({ field: "newPassword", key: "error.passwordsDoNotMatch" });
      return undefined;
    }
    return runStepAndShowError(async () => {
      await confirmPasswordReset(entry, email, code, newPassword);
      router.push(`${SIGN_IN_PATHS[entry]}?passwordChanged=1`);
    }, resetErrorForCognitoError);
  };

  /** Returns the message to show beside `field`, or null when the refused reset was not about it. */
  const errorMessageForField = (field: ResetError["field"]) =>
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
                    error={errorMessageForField("code")}
                  />
                  <SignInField
                    id="new-password"
                    type="password"
                    autoComplete="new-password"
                    label={t("newPassword.newPassword")}
                    hint={t("passwordHint")}
                    value={newPassword}
                    onChange={(event) => setNewPassword(event.target.value)}
                    error={errorMessageForField("newPassword")}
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
                    error={errorMessageForField("email")}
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
    // ForgotPassword reads the query string, so it is inside <Suspense>, as `SignInForm` explains.
    <Suspense>
      <ForgotPassword />
    </Suspense>
  );
}
