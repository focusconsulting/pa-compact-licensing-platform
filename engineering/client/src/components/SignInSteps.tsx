"use client";

import { useState } from "react";
import Link from "next/link";
import { Button, Form } from "@trussworks/react-uswds";
import { QRCodeSVG } from "qrcode.react";
import { useTranslation } from "react-i18next";

import PageHeading from "src/components/PageHeading";
import SignInField from "src/components/SignInField";
import { useAuth } from "src/contexts/AuthContext";
import type login from "src/i18n/en/login.json";
import {
  cognitoErrorCode,
  isSessionExpired,
  SignInResult,
  totpUri,
} from "src/lib/auth";

/** What Cognito asks for before it completes a sign-in. */
export type Challenge = Exclude<SignInResult, { type: "success" }>;

/** A message under `error` in the login strings. */
export type LoginErrorKey = `error.${keyof typeof login.error}`;

const CODE_ERROR_KEYS: Record<string, LoginErrorKey> = {
  CodeMismatchException: "error.codeIncorrect",
  // Cognito's answer to a wrong first code from a new authenticator app.
  EnableSoftwareTokenMFAException: "error.codeIncorrect",
  ExpiredCodeException: "error.codeExpired",
  LimitExceededException: "error.tooManyAttempts",
  TooManyFailedAttemptsException: "error.tooManyAttempts",
};

/** The message for a code Cognito refused. */
export function codeErrorKey(error: unknown): LoginErrorKey {
  return (
    CODE_ERROR_KEYS[cognitoErrorCode(error) ?? ""] ?? "error.codeNotAccepted"
  );
}

/** The message for a code from an authenticator app that Cognito refused. Cognito calls a code already used "expired", and the app shows a new one every 30 seconds. */
export function appCodeErrorKey(error: unknown): LoginErrorKey {
  return cognitoErrorCode(error) === "ExpiredCodeException"
    ? "error.appCodeExpired"
    : codeErrorKey(error);
}

/** The message for a new password Cognito refused. */
export function passwordErrorKey(error: unknown): LoginErrorKey {
  return cognitoErrorCode(error) === "InvalidPasswordException"
    ? "error.passwordRejected"
    : "error.passwordChangeFailed";
}

function StartOver({ onClick }: { onClick: () => void }) {
  const { t } = useTranslation("login");
  return (
    <p className="margin-top-3">
      <Button type="button" unstyled onClick={onClick}>
        {t("startOver")}
      </Button>
    </p>
  );
}

export interface SignInStepsProps {
  /** The email address being signed in, which the authenticator app shows beside its codes. */
  email: string;
  challenge: Challenge;
  /** Called with the next challenge when answering this one leads to another. */
  onChallenge: (next: Challenge) => void;
  onSignedIn: () => void;
  /** Called to go back to the email and password, with a message to show there, if any. */
  onStartOver: (message: string | null) => void;
}

/**
 * The steps of a sign-in after the password, one form for each challenge
 * Cognito sets: a user an admin created chooses a new password, a user with no
 * authenticator app sets one up, and every sign-in ends with a six-digit code
 * from that app. The staff and PA sign-in pages share them.
 */
export default function SignInSteps({
  email,
  challenge,
  onChallenge,
  onSignedIn,
  onStartOver,
}: SignInStepsProps) {
  const { completeNewPassword, verifyTotpSetup, answerTotp } = useAuth();
  const { t } = useTranslation("login");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  // Cognito gives the user a few minutes to answer a sign-in's challenges. After that no
  // answer can succeed, so the user is sent back to sign in again.
  async function answer(
    action: () => Promise<void>,
    errorKeyFor: (caught: unknown) => LoginErrorKey,
  ) {
    setError(null);
    setIsSubmitting(true);
    try {
      await action();
    } catch (caught: unknown) {
      if (isSessionExpired(caught)) {
        onStartOver(t("error.timedOut"));
      } else {
        setError(t(errorKeyFor(caught)));
      }
    } finally {
      setIsSubmitting(false);
    }
  }

  if (challenge.type === "newPasswordRequired") {
    const handleNewPassword = (event: React.FormEvent) => {
      event.preventDefault();
      if (newPassword !== confirmPassword) {
        setError(t("error.passwordsDoNotMatch"));
        return undefined;
      }
      return answer(async () => {
        const result = await completeNewPassword(
          challenge.user,
          newPassword,
          challenge.userAttributes,
        );
        if (result.type === "success") onSignedIn();
        else onChallenge(result);
      }, passwordErrorKey);
    };
    return (
      <>
        <PageHeading
          title={t("newPassword.heading")}
          intro={t("newPassword.intro")}
        />
        <Form onSubmit={handleNewPassword}>
          <SignInField
            id="new-password"
            type="password"
            autoComplete="new-password"
            label={t("newPassword.newPassword")}
            hint={t("passwordHint")}
            value={newPassword}
            onChange={(event) => setNewPassword(event.target.value)}
            error={error}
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
        <StartOver onClick={() => onStartOver(null)} />
      </>
    );
  }

  const enrolling = challenge.type === "totpSetupRequired";
  const handleCode = (event: React.FormEvent) => {
    event.preventDefault();
    return answer(async () => {
      if (challenge.type === "totpSetupRequired") {
        await verifyTotpSetup(challenge.user, code);
      } else {
        await answerTotp(challenge.user, code);
      }
      onSignedIn();
    }, appCodeErrorKey);
  };
  return (
    <>
      <PageHeading
        title={
          enrolling
            ? t("authenticator.setupHeading")
            : t("authenticator.codeHeading")
        }
      />
      {enrolling ? (
        <>
          <p>{t("authenticator.setupIntro")}</p>
          <ol className="usa-list">
            <li>
              <p className="margin-top-0">{t("authenticator.scan")}</p>
              <QRCodeSVG
                value={totpUri(email, challenge.secret)}
                title={t("authenticator.qrCodeTitle")}
                role="img"
                marginSize={4}
              />
              <p>
                {t("authenticator.openPrompt")}
                <a href={totpUri(email, challenge.secret)}>
                  {t("authenticator.openLink")}
                </a>
                .
              </p>
              <p>{t("authenticator.setupKeyPrompt")}</p>
              <p>
                <code data-testid="totp-secret">
                  {challenge.secret.match(/.{1,4}/g)?.join(" ")}
                </code>
              </p>
            </li>
            <li>{t("authenticator.enterSetupCode")}</li>
          </ol>
        </>
      ) : (
        <p>{t("authenticator.enterCode")}</p>
      )}
      <Form onSubmit={handleCode}>
        <SignInField
          id="totp-code"
          label={t("authenticator.code")}
          inputMode="numeric"
          autoComplete="one-time-code"
          pattern="[0-9]{6}"
          maxLength={6}
          value={code}
          onChange={(event) => setCode(event.target.value)}
          error={error}
        />
        <Button type="submit" className="margin-top-3" disabled={isSubmitting}>
          {isSubmitting
            ? t("authenticator.submitting")
            : t("authenticator.submit")}
        </Button>
      </Form>
      {!enrolling && (
        <p className="margin-top-3">
          <Link href="/cant-get-a-code">{t("authenticator.cantGetACode")}</Link>
        </p>
      )}
      <StartOver onClick={() => onStartOver(null)} />
    </>
  );
}
