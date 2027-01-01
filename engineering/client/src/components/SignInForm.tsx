"use client";

import { ReactNode, Suspense, lazy, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import {
  Alert,
  AlertHeading,
  AlertText,
  Button,
  Form,
} from "@trussworks/react-uswds";
import { useTranslation } from "react-i18next";

import PageHeading from "src/components/PageHeading";
import SignInField from "src/components/SignInField";
import SignInSteps, {
  type SignInChallenge,
  type LoginErrorKey,
} from "src/components/SignInSteps";
import { useAuth } from "src/contexts/AuthContext";
import { cognitoErrorCode, type SignInEntry } from "src/lib/auth";

// The password every user in the local Cognito mock shares. A build for a deployed
// environment leaves it unset, so that build contains neither the list of the mock's users
// to sign in as nor the module that shows it (ADR-0020).
const DEV_PASSWORD = process.env.NEXT_PUBLIC_DEV_SIGN_IN_PASSWORD;
const DevSignIns = process.env.NEXT_PUBLIC_DEV_SIGN_IN_PASSWORD
  ? lazy(() => import("src/components/DevSignIns"))
  : null;

/** The key of the message, in the login translation file, for each error code Cognito gives when it refuses a sign-in. */
const MESSAGE_KEY_FOR_COGNITO_SIGN_IN_ERROR: Record<string, LoginErrorKey> = {
  // Cognito gives the same answer for an unknown email and a wrong password.
  NotAuthorizedException: "error.incorrectEmailOrPassword",
  UserNotFoundException: "error.incorrectEmailOrPassword",
  PasswordResetRequiredException: "error.passwordResetRequired",
  // A PA who created an account and never entered the code that confirms the email.
  UserNotConfirmedException: "error.notConfirmed",
  LimitExceededException: "error.tooManyAttempts",
  TooManyRequestsException: "error.tooManyAttempts",
};

/** Returns the key of the message for `error`, which Cognito raised when it refused a sign-in. Returns the key of a general message for an error it does not know. */
export function signInErrorKey(error: unknown): LoginErrorKey {
  return (
    MESSAGE_KEY_FOR_COGNITO_SIGN_IN_ERROR[cognitoErrorCode(error) ?? ""] ??
    "error.signInFailed"
  );
}

export interface SignInFormProps {
  entry: SignInEntry;
  /** Shown above the heading, such as the name of who this sign-in is for. */
  eyebrow?: string;
  /** Links under the form, such as "Forgot password?". */
  children?: ReactNode;
}

/**
 * A sign-in page's email and password form, on the entry's user pool, then the
 * steps Cognito asks for after it. A successful sign-in goes to the dashboard.
 * With `?passwordChanged=1` in the address, as the password reset sends, it
 * says the password was changed; with `?signedOut=idle`, as an idle sign-out
 * sends, it says why the person was signed out. A page shows this form inside `<Suspense>`:
 * Next.js cannot build a page that reads the query string unless the part that reads it is
 * inside `<Suspense>`.
 */
export default function SignInForm({
  entry,
  eyebrow,
  children,
}: SignInFormProps) {
  const { signIn } = useAuth();
  const router = useRouter();
  const params = useSearchParams();
  const { t } = useTranslation("login");

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [challenge, setChallenge] = useState<SignInChallenge | null>(null);

  const goToDashboard = () => router.push("/dashboard");

  /** Signs in with the email address and password given. Goes to the dashboard, or shows the next step Cognito asks for, or shows why the sign-in was refused. */
  async function signInWith(emailAddress: string, passwordEntered: string) {
    setError(null);
    setIsSubmitting(true);
    try {
      const result = await signIn(entry, emailAddress, passwordEntered);
      if (result.type === "success") goToDashboard();
      else setChallenge(result);
    } catch (caught: unknown) {
      setError(t(signInErrorKey(caught)));
    } finally {
      setIsSubmitting(false);
    }
  }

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

  // Goes back to the sign-in form, keeping the email address and showing `message` if given.
  const startOver = (message: string | null) => {
    setChallenge(null);
    setPassword("");
    setError(message);
  };

  return (
    <div className="usa-section">
      <div className="grid-container">
        <div className="grid-row">
          <div className="grid-col-12 tablet:grid-col-8 desktop:grid-col-6">
            {challenge ? (
              <SignInSteps
                email={email}
                challenge={challenge}
                onChallenge={setChallenge}
                onSignedIn={goToDashboard}
                onStartOver={startOver}
              />
            ) : (
              <>
                {eyebrow && (
                  <p className="text-bold margin-top-0 margin-bottom-1">
                    {eyebrow}
                  </p>
                )}
                <PageHeading title={t("signIn.heading")} />
                {params.get("signedOut") === "idle" && (
                  <Alert type="info" slim className="margin-bottom-3">
                    <AlertText>{t("idle.signedOut")}</AlertText>
                  </Alert>
                )}
                {params.get("passwordChanged") && (
                  <Alert type="success" slim className="margin-bottom-3">
                    <AlertHeading level="h2">
                      {t("passwordChanged.heading")}
                    </AlertHeading>
                    <AlertText>{t("passwordChanged.text")}</AlertText>
                  </Alert>
                )}
                {error && (
                  <Alert type="error" slim className="margin-bottom-3">
                    <AlertHeading level="h2">{t("error.heading")}</AlertHeading>
                    <AlertText>{error}</AlertText>
                  </Alert>
                )}
                <div className="bg-base-lightest padding-3 border border-base-lighter radius-md">
                  <Form onSubmit={handleSignIn}>
                    <SignInField
                      id="email"
                      type="email"
                      autoComplete="username"
                      label={t("signIn.email")}
                      value={email}
                      onChange={(event) => setEmail(event.target.value)}
                    />
                    <SignInField
                      id="password"
                      type="password"
                      autoComplete="current-password"
                      label={t("signIn.password")}
                      value={password}
                      onChange={(event) => setPassword(event.target.value)}
                    />
                    <Button
                      type="submit"
                      className="margin-top-3"
                      disabled={isSubmitting}
                    >
                      {isSubmitting
                        ? t("signIn.submitting")
                        : t("signIn.submit")}
                    </Button>
                  </Form>
                </div>
                {children}
                {DevSignIns && (
                  <Suspense>
                    <DevSignIns entry={entry} onPick={signInAsMockUser} />
                  </Suspense>
                )}
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
