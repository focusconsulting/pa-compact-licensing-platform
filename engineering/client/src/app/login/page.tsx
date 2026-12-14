"use client";

import { Suspense, lazy, useState } from "react";
import { useRouter } from "next/navigation";
import {
  Alert,
  AlertHeading,
  AlertText,
  Button,
  Form,
  Label,
  TextInput,
} from "@trussworks/react-uswds";
import { QRCodeSVG } from "qrcode.react";
import { useTranslation } from "react-i18next";
import { useAuth } from "src/contexts/AuthContext";
import { SignInResult, isSessionExpired, totpUri } from "src/lib/auth";

// The password every user in the local Cognito mock shares. A build for a deployed
// environment leaves it unset, so that build contains neither the list of the mock's users
// to sign in as nor the module that shows it (ADR-0020).
const DEV_PASSWORD = process.env.NEXT_PUBLIC_DEV_SIGN_IN_PASSWORD;
const DevSignIns = process.env.NEXT_PUBLIC_DEV_SIGN_IN_PASSWORD
  ? lazy(() => import("src/components/DevSignIns"))
  : null;

/** What Cognito asks for before it completes a sign-in. */
type Challenge = Exclude<SignInResult, { type: "success" }>;
/** A challenge answered with a code from an authenticator app: enrolling the app, or a later sign-in. */
type TotpChallenge = Extract<
  Challenge,
  { type: "totpSetupRequired" | "totpRequired" }
>;

function ErrorAlert({ error }: { error: string | null }) {
  const { t } = useTranslation("login");
  if (!error) return null;
  return (
    <Alert type="error" slim className="margin-bottom-3">
      <AlertHeading level="h2">{t("error.heading")}</AlertHeading>
      <AlertText>{error}</AlertText>
    </Alert>
  );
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

/**
 * The sign-in page. It signs the user in with Cognito, then shows a form for
 * each challenge Cognito sets: a user an admin created chooses a new password,
 * a user with no authenticator app enrols one, and every sign-in ends with a
 * six-digit code from that app.
 */
export default function LoginPage() {
  const { signIn, completeNewPassword, verifyTotpSetup, answerTotp } =
    useAuth();
  const router = useRouter();
  const { t } = useTranslation("login");

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [challenge, setChallenge] = useState<Challenge | null>(null);

  function continueSignIn(result: SignInResult) {
    if (result.type === "success") {
      router.push("/dashboard");
    } else {
      setChallenge(result);
    }
  }

  // Runs a form's action with the submit button disabled, and shows the error if the action
  // fails. `fallbackError` is shown when the failure carries no message.
  async function runFormAction(
    action: () => Promise<void>,
    fallbackError: string,
  ) {
    setError(null);
    setIsSubmitting(true);
    try {
      await action();
    } catch (caught: unknown) {
      setError(caught instanceof Error ? caught.message : fallbackError);
    } finally {
      setIsSubmitting(false);
    }
  }

  // Goes back to the sign-in form, keeping the email address and showing `message` if given.
  function startOver(message: string | null) {
    setChallenge(null);
    setPassword("");
    setNewPassword("");
    setConfirmPassword("");
    setCode("");
    setError(message);
  }

  // Cognito gives the user a few minutes to answer a sign-in's challenges. After that no
  // answer can succeed, so the user is sent back to sign in again.
  const answerChallenge = (
    action: () => Promise<void>,
    fallbackError: string,
  ) =>
    runFormAction(async () => {
      try {
        await action();
      } catch (caught: unknown) {
        if (!isSessionExpired(caught)) throw caught;
        startOver(t("error.timedOut"));
      }
    }, fallbackError);

  const signInWith = (emailAddress: string, passwordEntered: string) =>
    runFormAction(
      async () => continueSignIn(await signIn(emailAddress, passwordEntered)),
      t("error.signInFailed"),
    );

  const handleSignIn = (event: React.FormEvent) => {
    event.preventDefault();
    return signInWith(email, password);
  };

  // Signs in as one of the local Cognito mock's users. It fills in the form as well, so that a
  // failed sign-in leaves what was tried on screen.
  const signInAsMockUser = (mockUserEmail: string) => {
    setEmail(mockUserEmail);
    setPassword(DEV_PASSWORD as string);
    void signInWith(mockUserEmail, DEV_PASSWORD as string);
  };

  function handleNewPassword(
    event: React.FormEvent,
    newPasswordChallenge: Extract<Challenge, { type: "newPasswordRequired" }>,
  ) {
    event.preventDefault();
    if (newPassword !== confirmPassword) {
      setError(t("error.passwordsDoNotMatch"));
      return undefined;
    }
    return answerChallenge(
      async () =>
        continueSignIn(
          await completeNewPassword(
            newPasswordChallenge.user,
            newPassword,
            newPasswordChallenge.userAttributes,
          ),
        ),
      t("error.passwordChangeFailed"),
    );
  }

  function handleAuthenticatorCode(
    event: React.FormEvent,
    totpChallenge: TotpChallenge,
  ) {
    event.preventDefault();
    return answerChallenge(async () => {
      if (totpChallenge.type === "totpSetupRequired") {
        await verifyTotpSetup(totpChallenge.user, code);
      } else {
        await answerTotp(totpChallenge.user, code);
      }
      router.push("/dashboard");
    }, t("error.codeNotAccepted"));
  }

  if (challenge?.type === "newPasswordRequired") {
    return (
      <div className="usa-section">
        <div className="grid-container">
          <div className="grid-row">
            <div className="grid-col-12 tablet:grid-col-8 desktop:grid-col-6">
              <h1 className="margin-top-0 margin-bottom-2">
                {t("newPassword.heading")}
              </h1>
              <p>{t("newPassword.intro")}</p>
              <ErrorAlert error={error} />
              <Form onSubmit={(event) => handleNewPassword(event, challenge)}>
                <Label htmlFor="new-password">
                  {t("newPassword.newPassword")}
                </Label>
                <TextInput
                  id="new-password"
                  name="new-password"
                  type="password"
                  value={newPassword}
                  onChange={(event) => setNewPassword(event.target.value)}
                  required
                />
                <Label htmlFor="confirm-password">
                  {t("newPassword.confirmPassword")}
                </Label>
                <TextInput
                  id="confirm-password"
                  name="confirm-password"
                  type="password"
                  value={confirmPassword}
                  onChange={(event) => setConfirmPassword(event.target.value)}
                  required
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
              <StartOver onClick={() => startOver(null)} />
            </div>
          </div>
        </div>
      </div>
    );
  }

  if (challenge) {
    const enrolling = challenge.type === "totpSetupRequired";
    return (
      <div className="usa-section">
        <div className="grid-container">
          <div className="grid-row">
            <div className="grid-col-12 tablet:grid-col-8 desktop:grid-col-6">
              <h1 className="margin-top-0 margin-bottom-2">
                {enrolling
                  ? t("authenticator.setupHeading")
                  : t("authenticator.codeHeading")}
              </h1>
              {enrolling ? (
                <>
                  <p>{t("authenticator.scan")}</p>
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
                    {t("authenticator.setupKeyPrompt")}
                  </p>
                  <p>
                    <code data-testid="totp-secret">
                      {challenge.secret.match(/.{1,4}/g)?.join(" ")}
                    </code>
                  </p>
                  <p>{t("authenticator.enterSetupCode")}</p>
                </>
              ) : (
                <p>{t("authenticator.enterCode")}</p>
              )}
              <ErrorAlert error={error} />
              <Form
                onSubmit={(event) => handleAuthenticatorCode(event, challenge)}
              >
                <Label htmlFor="totp-code">{t("authenticator.code")}</Label>
                <TextInput
                  id="totp-code"
                  name="totp-code"
                  type="text"
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  pattern="[0-9]{6}"
                  maxLength={6}
                  value={code}
                  onChange={(event) => setCode(event.target.value)}
                  required
                />
                <Button
                  type="submit"
                  className="margin-top-3"
                  disabled={isSubmitting}
                >
                  {isSubmitting
                    ? t("authenticator.submitting")
                    : t("authenticator.submit")}
                </Button>
              </Form>
              <StartOver onClick={() => startOver(null)} />
            </div>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="usa-section">
      <div className="grid-container">
        <div className="grid-row">
          <div className="grid-col-12 tablet:grid-col-8 desktop:grid-col-6">
            <h1 className="margin-top-0 margin-bottom-3">
              {t("signIn.heading")}
            </h1>
            <ErrorAlert error={error} />
            <div className="bg-base-lightest padding-3 border border-base-lighter radius-md">
              <Form onSubmit={handleSignIn}>
                <Label htmlFor="email">{t("signIn.email")}</Label>
                <TextInput
                  id="email"
                  name="email"
                  type="email"
                  value={email}
                  onChange={(event) => setEmail(event.target.value)}
                  required
                />
                <Label htmlFor="password">{t("signIn.password")}</Label>
                <TextInput
                  id="password"
                  name="password"
                  type="password"
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  required
                />
                <Button
                  type="submit"
                  className="margin-top-3"
                  disabled={isSubmitting}
                >
                  {isSubmitting ? t("signIn.submitting") : t("signIn.submit")}
                </Button>
              </Form>
            </div>
            {DevSignIns && (
              <Suspense>
                <DevSignIns onPick={signInAsMockUser} />
              </Suspense>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
