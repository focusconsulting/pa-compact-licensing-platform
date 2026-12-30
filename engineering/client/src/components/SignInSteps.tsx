"use client";

import { useState } from "react";
import Link from "next/link";
import { Button, Form } from "@trussworks/react-uswds";
import { QRCodeSVG } from "qrcode.react";
import { Trans, useTranslation } from "react-i18next";

import PageHeading from "src/components/PageHeading";
import SignInField from "src/components/SignInField";
import { useAuth } from "src/contexts/AuthContext";
import type login from "src/i18n/en/login.json";
import {
  cognitoErrorCode,
  isSessionExpired,
  SignInResult,
  buildAuthenticatorEnrolmentUri,
} from "src/lib/auth";

/** What Cognito asks for before it completes a sign-in. */
export type SignInChallenge = Exclude<SignInResult, { type: "success" }>;

/** A message under `error` in the login strings. */
export type LoginErrorKey = `error.${keyof typeof login.error}`;

/** The key of the message, in the login translation file, for each error code Cognito gives when it refuses a code. */
const MESSAGE_KEY_FOR_COGNITO_CODE_ERROR: Record<string, LoginErrorKey> = {
  CodeMismatchException: "error.codeIncorrect",
  // Cognito's answer to a wrong first code from a new authenticator app.
  EnableSoftwareTokenMFAException: "error.codeIncorrect",
  ExpiredCodeException: "error.codeExpired",
  LimitExceededException: "error.tooManyAttempts",
  TooManyFailedAttemptsException: "error.tooManyAttempts",
};

/** Returns the key of the message for `error`, which Cognito raised when it refused a code. Returns the key of a general message for an error it does not know. */
export function codeErrorKey(error: unknown): LoginErrorKey {
  return (
    MESSAGE_KEY_FOR_COGNITO_CODE_ERROR[cognitoErrorCode(error) ?? ""] ??
    "error.codeNotAccepted"
  );
}

/** Returns the key of the message for `error`, which Cognito raised when it refused a code from an authenticator app. Cognito calls a code already used "expired", and the app shows a new one every 30 seconds. */
export function appCodeErrorKey(error: unknown): LoginErrorKey {
  return cognitoErrorCode(error) === "ExpiredCodeException"
    ? "error.appCodeExpired"
    : codeErrorKey(error);
}

/** Returns the key of the message for `error`, which Cognito raised when it refused a new password. */
export function passwordErrorKey(error: unknown): LoginErrorKey {
  return cognitoErrorCode(error) === "InvalidPasswordException"
    ? "error.passwordRejected"
    : "error.passwordChangeFailed";
}

/** A button that takes the person back to the email and password form. */
function StartOverButton({ onClick }: { onClick: () => void }) {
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
  challenge: SignInChallenge;
  /** Called with the next challenge when answering this one leads to another. */
  onChallenge: (next: SignInChallenge) => void;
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

  /**
   * Runs `action`, which answers the challenge, with the form disabled. When it fails, shows the
   * message whose key `errorKeyFor` returns for the error. Cognito gives the user a few minutes to
   * answer a sign-in's challenges. After that no answer can succeed, so the user is sent back to
   * sign in again.
   */
  async function answerChallengeAndShowError(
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
      return answerChallengeAndShowError(async () => {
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
        <StartOverButton onClick={() => onStartOver(null)} />
      </>
    );
  }

  const isEnrollingAuthenticatorApp = challenge.type === "totpSetupRequired";
  const handleCode = (event: React.FormEvent) => {
    event.preventDefault();
    return answerChallengeAndShowError(async () => {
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
          isEnrollingAuthenticatorApp
            ? t("authenticator.setupHeading")
            : t("authenticator.codeHeading")
        }
      />
      {isEnrollingAuthenticatorApp ? (
        <>
          <p>{t("authenticator.setupIntro")}</p>
          <ol className="usa-list">
            <li>
              <p className="margin-top-0">{t("authenticator.scan")}</p>
              <QRCodeSVG
                value={buildAuthenticatorEnrolmentUri(email, challenge.secret)}
                title={t("authenticator.qrCodeTitle")}
                role="img"
                // The blank border a scanner needs around the code, in squares of the code.
                marginSize={4}
              />
              <p>
                <Trans
                  t={t}
                  i18nKey="authenticator.openInApp"
                  components={{
                    appLink: (
                      // eslint-disable-next-line jsx-a11y/anchor-has-content, jsx-a11y/control-has-associated-label -- `Trans` puts the link's words, from the translation, inside this element
                      <a
                        href={buildAuthenticatorEnrolmentUri(
                          email,
                          challenge.secret,
                        )}
                      />
                    ),
                  }}
                />
              </p>
              <p>{t("authenticator.setupKeyPrompt")}</p>
              <p>
                {/* The key is shown in groups of four characters so it is easier to type. */}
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
      {!isEnrollingAuthenticatorApp && (
        <p className="margin-top-3">
          <Link href="/cant-get-a-code">{t("authenticator.cantGetACode")}</Link>
        </p>
      )}
      <StartOverButton onClick={() => onStartOver(null)} />
    </>
  );
}
