"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Alert, AlertText, Button, Form } from "@trussworks/react-uswds";
import { useTranslation } from "react-i18next";

import PageHeading from "src/components/PageHeading";
import SignInField from "src/components/SignInField";
import SignInSteps, {
  type Challenge,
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

type Step = "details" | "check" | "closed" | "confirm" | "signIn";

// A refused password or email address is shown beside its field, on the first step.
const FIELD_OF_ERROR: Partial<Record<LoginErrorKey, "email" | "password">> = {
  "error.passwordRejected": "password",
  "error.emailInvalid": "email",
};

const SIGN_UP_ERROR_KEYS: Record<string, LoginErrorKey> = {
  InvalidPasswordException: "error.passwordRejected",
  InvalidParameterException: "error.emailInvalid",
  LimitExceededException: "error.tooManyAttempts",
  TooManyRequestsException: "error.tooManyAttempts",
};

/** The message for a sign-up Cognito refused. */
export function signUpErrorKey(error: unknown): LoginErrorKey {
  return (
    SIGN_UP_ERROR_KEYS[cognitoErrorCode(error) ?? ""] ?? "error.signUpFailed"
  );
}

/**
 * A PA creates an account: their email address and a password, a check that
 * the address is right, then the code Cognito emails to confirm it. They are
 * then signed in, set up their sign-in code, and reach the dashboard, where
 * their first request creates their records. An email that already has an
 * account gets the same pages as a new one. The password stays in memory only
 * until the sign-in that follows.
 */
export default function CreateAccountPage() {
  const { t } = useTranslation("login");
  const { signIn } = useAuth();
  const router = useRouter();

  const [step, setStep] = useState<Step>("details");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [challenge, setChallenge] = useState<Challenge | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [fieldError, setFieldError] = useState<{
    field: "email" | "password";
    message: string;
  } | null>(null);
  const [codeResent, setCodeResent] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);

  const goToDashboard = () => router.push("/dashboard");

  async function submit(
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
      const key = signUpErrorKey(caught);
      const field = FIELD_OF_ERROR[key];
      if (field) {
        setFieldError({ field, message: t(key) });
        setStep("details");
      } else {
        setError(t(key));
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  // The password is still in memory, so the PA is signed in right after confirming.
  const handleConfirm = (event: React.FormEvent) => {
    event.preventDefault();
    let confirmed = false;
    return submit(
      async () => {
        await confirmSignUp(email, code);
        confirmed = true;
        const result = await signIn("pa", email, password);
        setPassword("");
        if (result.type === "success") {
          goToDashboard();
        } else {
          setChallenge(result);
          setStep("signIn");
        }
      },
      (caught) => (confirmed ? signInErrorKey(caught) : codeErrorKey(caught)),
    );
  };

  const handleResend = async () => {
    await resendSignUpCode(email);
    setCodeResent(true);
  };

  const page = (content: React.ReactNode) => (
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
    return page(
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
    return page(
      <>
        <PageHeading title={t("createAccount.heading")} />
        <Alert type="info" slim>
          <AlertText>{t("createAccount.closed")}</AlertText>
        </Alert>
      </>,
    );
  }

  if (step === "confirm") {
    return page(
      <>
        <PageHeading
          title={t("createAccount.confirm.heading")}
          intro={t("createAccount.confirm.text", { email })}
        />
        <p>
          {t("createAccount.confirm.alreadyHaveAccount")}
          <Link href={SIGN_IN_PATHS.pa}>
            {t("createAccount.confirm.signInInstead")}
          </Link>
          .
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
    return page(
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

  return page(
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
