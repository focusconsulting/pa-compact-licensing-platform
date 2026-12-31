"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Alert, AlertText, Button, Form } from "@trussworks/react-uswds";
import { Trans, useTranslation } from "react-i18next";

import PageHeading from "src/components/PageHeading";
import SignInField from "src/components/SignInField";
import SignInSteps, {
  type SignInChallenge,
  codeErrorKey,
  type LoginErrorKey,
} from "src/components/SignInSteps";
import { signInErrorKey } from "src/components/SignInForm";
import { useAuth } from "src/contexts/AuthContext";
import {
  cognitoErrorCode,
  confirmSignUp,
  resendSignUpCode,
  SIGN_IN_PATHS,
  signUp,
} from "src/lib/auth";

/** Where the PA is in creating an account: entering their details, checking the email address, told that accounts cannot be created here, confirming the emailed code, or answering the sign-in that follows. */
type CreateAccountStep = "details" | "check" | "closed" | "confirm" | "signIn";

/** The field each message is shown beside, on the first step: a refused password or email address. Any other message is shown on the step that raised it. */
const FIELD_FOR_ERROR_MESSAGE_KEY: Partial<
  Record<LoginErrorKey, "email" | "password">
> = {
  "error.passwordRejected": "password",
  "error.emailInvalid": "email",
};

/** The key of the message, in the login translation file, for each error code Cognito gives when it refuses a sign-up. */
const MESSAGE_KEY_FOR_COGNITO_SIGN_UP_ERROR: Record<string, LoginErrorKey> = {
  InvalidPasswordException: "error.passwordRejected",
  InvalidParameterException: "error.emailInvalid",
  LimitExceededException: "error.tooManyAttempts",
  TooManyRequestsException: "error.tooManyAttempts",
};

/** Returns the key of the message for `error`, which Cognito raised when it refused a sign-up. Returns the key of a general message for an error it does not know. */
export function signUpErrorKey(error: unknown): LoginErrorKey {
  return (
    MESSAGE_KEY_FOR_COGNITO_SIGN_UP_ERROR[cognitoErrorCode(error) ?? ""] ??
    "error.signUpFailed"
  );
}

/**
 * A PA creates an account: their email address and a password, a check that
 * the address is right, then the code Cognito emails to confirm it. They are
 * then signed in, set up their sign-in code, and reach the dashboard, where
 * the API creates the PA's user and profile the first time it hears from
 * them. An email that already has an
 * account gets the same pages as a new one, and no code arrives for it, so the
 * code step tells everyone how to sign in or reset a password. The password
 * stays in memory only until the sign-in that follows.
 */
export default function CreateAccountPage() {
  const { t } = useTranslation("login");
  const { signIn } = useAuth();
  const router = useRouter();

  const [step, setStep] = useState<CreateAccountStep>("details");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [challenge, setChallenge] = useState<SignInChallenge | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [fieldError, setFieldError] = useState<{
    field: "email" | "password";
    message: string;
  } | null>(null);
  const [codeResent, setCodeResent] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);

  const goToDashboard = () => router.push("/dashboard");

  /** Runs `action` with the buttons disabled. When it fails, shows the message whose key `errorKeyFor` returns for the error. */
  async function runStepAndShowError(
    action: () => Promise<void>,
    errorKeyFor: (caught: unknown) => LoginErrorKey,
  ) {
    setError(null);
    setIsSubmitting(true);
    try {
      await action();
    } catch (caught: unknown) {
      setError(t(errorKeyFor(caught)));
    } finally {
      setIsSubmitting(false);
    }
  }

  const handleDetails = (event: React.FormEvent) => {
    event.preventDefault();
    setError(null);
    setFieldError(null);
    setStep("check");
  };

  const handleCreate = async () => {
    setError(null);
    setIsSubmitting(true);
    try {
      const result = await signUp(email, password);
      setStep(result === "closed" ? "closed" : "confirm");
    } catch (caught: unknown) {
      const errorMessageKey = signUpErrorKey(caught);
      const field = FIELD_FOR_ERROR_MESSAGE_KEY[errorMessageKey];
      if (field) {
        setFieldError({ field, message: t(errorMessageKey) });
        setStep("details");
      } else {
        setError(t(errorMessageKey));
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  // The password is still in memory, so the PA is signed in right after confirming.
  const handleConfirm = (event: React.FormEvent) => {
    event.preventDefault();
    let isEmailConfirmed = false;
    return runStepAndShowError(
      async () => {
        await confirmSignUp(email, code);
        isEmailConfirmed = true;
        const result = await signIn("pa", email, password);
        setPassword("");
        if (result.type === "success") {
          goToDashboard();
        } else {
          setChallenge(result);
          setStep("signIn");
        }
      },
      (caught) =>
        isEmailConfirmed ? signInErrorKey(caught) : codeErrorKey(caught),
    );
  };

  const handleResend = async () => {
    await resendSignUpCode(email);
    setCodeResent(true);
  };

  /** Returns `content` in the narrow column every step of the page is shown in. */
  const renderInNarrowColumn = (content: React.ReactNode) => (
    <div className="usa-section">
      <div className="grid-container">
        <div className="grid-row">
          <div className="grid-col-12 tablet:grid-col-8 desktop:grid-col-6">
            {content}
          </div>
        </div>
      </div>
    </div>
  );

  if (step === "signIn" && challenge) {
    return renderInNarrowColumn(
      <SignInSteps
        email={email}
        challenge={challenge}
        onChallenge={setChallenge}
        onSignedIn={goToDashboard}
        onStartOver={() => router.push(SIGN_IN_PATHS.pa)}
      />,
    );
  }

  if (step === "closed") {
    return renderInNarrowColumn(
      <>
        <PageHeading title={t("createAccount.heading")} />
        <Alert type="info" slim>
          <AlertText>{t("createAccount.closed")}</AlertText>
        </Alert>
      </>,
    );
  }

  if (step === "confirm") {
    return renderInNarrowColumn(
      <>
        <PageHeading
          title={t("createAccount.confirm.heading")}
          intro={t("createAccount.confirm.text", { email })}
        />
        <p>
          <Trans
            t={t}
            i18nKey="createAccount.confirm.noCode"
            components={{
              signInLink: <Link href={SIGN_IN_PATHS.pa} />,
              resetLink: <Link href="/forgot-password?entry=pa" />,
            }}
          />
        </p>
        {codeResent && (
          <Alert type="success" slim className="margin-bottom-3">
            <AlertText>
              {t("createAccount.confirm.resent", { email })}
            </AlertText>
          </Alert>
        )}
        <Form onSubmit={handleConfirm}>
          <SignInField
            id="confirmation-code"
            label={t("createAccount.confirm.code")}
            inputMode="numeric"
            autoComplete="one-time-code"
            value={code}
            onChange={(event) => setCode(event.target.value)}
            error={error}
          />
          <Button
            type="submit"
            className="margin-top-3"
            disabled={isSubmitting}
          >
            {isSubmitting
              ? t("createAccount.confirm.submitting")
              : t("createAccount.confirm.submit")}
          </Button>
        </Form>
        <p className="margin-top-3">
          <Button
            type="button"
            unstyled
            onClick={() => {
              void handleResend();
            }}
          >
            {t("createAccount.confirm.resend")}
          </Button>
        </p>
      </>,
    );
  }

  if (step === "check") {
    return renderInNarrowColumn(
      <>
        <PageHeading
          title={t("createAccount.check.heading")}
          intro={t("createAccount.check.text")}
        />
        <p className="font-body-lg text-bold">{email}</p>
        {error && (
          <Alert type="error" slim className="margin-bottom-3">
            <AlertText>{error}</AlertText>
          </Alert>
        )}
        <Button
          type="button"
          outline
          onClick={() => {
            setError(null);
            setStep("details");
          }}
        >
          {t("createAccount.check.change")}
        </Button>
        <Button
          type="button"
          disabled={isSubmitting}
          onClick={() => {
            void handleCreate();
          }}
        >
          {isSubmitting
            ? t("createAccount.check.submitting")
            : t("createAccount.check.submit")}
        </Button>
      </>,
    );
  }

  return renderInNarrowColumn(
    <>
      <PageHeading
        title={t("createAccount.heading")}
        intro={t("createAccount.intro")}
      />
      <Form onSubmit={handleDetails}>
        <SignInField
          id="email"
          type="email"
          autoComplete="username"
          label={t("signIn.email")}
          value={email}
          onChange={(event) => setEmail(event.target.value)}
          error={fieldError?.field === "email" ? fieldError.message : null}
        />
        <SignInField
          id="password"
          type="password"
          autoComplete="new-password"
          label={t("signIn.password")}
          hint={t("passwordHint")}
          value={password}
          onChange={(event) => setPassword(event.target.value)}
          error={fieldError?.field === "password" ? fieldError.message : null}
        />
        <Button type="submit" className="margin-top-3">
          {t("createAccount.submit")}
        </Button>
      </Form>
      <p className="margin-top-3">
        {t("createAccount.haveAccount")}{" "}
        <Link href={SIGN_IN_PATHS.pa}>{t("createAccount.signIn")}</Link>
      </p>
    </>,
  );
}
