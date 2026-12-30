"use client";

import { Button } from "@trussworks/react-uswds";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";

import ChangeForm from "src/app/profile/ChangeForm";
import ProfilePageFrame from "src/app/profile/ProfilePageFrame";
import {
  problemFromApiError,
  useChangeFormState,
} from "src/app/profile/useChangeFormState";
import ProtectedRoute from "src/components/ProtectedRoute";
import { TextField } from "src/components/TextField";
import { confirmEmailChange, requestEmailChange } from "src/lib/profile";

/** What is wrong with the new email address: left empty, not one the API takes, or asked for too often to send another code. */
type EmailProblem = "email" | "emailInvalid" | "emailRateLimited";

/** What is wrong with the code, or why the change can't be finished with it. */
type EmailCodeProblem =
  "code" | "codeFormat" | "codeInvalid" | "codeCancelled" | "emailTaken";

// A code is six digits. The API refuses any other with a validation error, so the page checks first.
const SIX_DIGIT_CODE_PATTERN = /^\d{6}$/;

// The problem shown for each error code the API gives when asked to send a code. It gives a
// validation error both for an address that isn't one and for the PA's current address.
const emailProblemFromApiError = problemFromApiError<EmailProblem>({
  VALIDATION_ERROR: "emailInvalid",
  RATE_LIMITED: "emailRateLimited",
});

// The problem shown for each error code the API gives when it refuses a code. `NOT_FOUND` means
// no request is waiting: the fifth wrong code or a newer request cancelled it. When
// another account has the new address, no code is sent and every code gets CODE_INVALID, so the
// page says the same for a taken address as for a wrong code, and points the PA to the email.
const codeProblemFromApiError = problemFromApiError<EmailCodeProblem>({
  VALIDATION_ERROR: "codeFormat",
  CODE_INVALID: "codeInvalid",
  NOT_FOUND: "codeCancelled",
  USER_EXISTS: "emailTaken",
});

// The problem shown when the API refuses to send a new code. The address is one the API already
// accepted, so the only refusal is for asking too often.
const resendProblemFromApiError = problemFromApiError<"emailRateLimited">({
  RATE_LIMITED: "emailRateLimited",
});

/** The first step: the PA types their new email address, and the API emails a code to it. `onCodeSent` is called with the address once the code is sent. */
function NewEmailForm({ onCodeSent }: { onCodeSent: (email: string) => void }) {
  const { t } = useTranslation("profile");
  const form = useForm<{ email: string }>();
  const changeState = useChangeFormState<EmailProblem>();

  /** Asks the API to email a code to the address typed, unless it is empty. */
  const sendCode = () => {
    const email = form.getValues("email").trim();
    if (!email) {
      changeState.setProblem("email");
      return;
    }
    changeState.sendChange(
      () => requestEmailChange(email).then(() => onCodeSent(email)),
      emailProblemFromApiError,
    );
  };

  return (
    <ChangeForm
      form={form}
      title={t("emailTitle")}
      intro={t("email.intro")}
      submitLabel={t("email.sendCode")}
      problemsToFix={
        changeState.problem
          ? [{ id: "email", message: t(`fix.${changeState.problem}`) }]
          : []
      }
      failure={changeState.failure}
      isSaving={changeState.isSaving}
      onSave={sendCode}
    >
      <TextField
        id="email"
        type="email"
        autoComplete="email"
        label={t("email.label")}
        error={
          changeState.problem ? t(`fix.${changeState.problem}`) : undefined
        }
      />
    </ChangeForm>
  );
}

/** The second step: the PA types the code emailed to `email`, which changes their email. They can ask for a new code, or go back to use a different address. */
function EmailCodeForm({
  email,
  onUseDifferent,
}: {
  email: string;
  onUseDifferent: () => void;
}) {
  const { t } = useTranslation("profile");
  const router = useRouter();
  const form = useForm<{ code: string }>();
  const changeState = useChangeFormState<
    EmailCodeProblem | "emailRateLimited"
  >();
  const problemMessage = changeState.problem
    ? t(`fix.${changeState.problem}`, { email })
    : undefined;
  const [wasCodeResent, setWasCodeResent] = useState(false);

  /** Sends the code typed to the API, unless it is empty or not six digits, then goes back to the profile. */
  const confirmEmailWithCode = () => {
    const code = form.getValues("code").trim();
    if (!code) {
      changeState.setProblem("code");
      return;
    }
    if (!SIX_DIGIT_CODE_PATTERN.test(code)) {
      changeState.setProblem("codeFormat");
      return;
    }
    changeState.sendChange(
      () =>
        confirmEmailChange(code).then(() =>
          router.push("/profile?saved=email"),
        ),
      codeProblemFromApiError,
    );
  };

  /** Asks the API to email a new code to the same address, and clears the code typed. */
  const resendCode = () => {
    setWasCodeResent(false);
    form.reset({ code: "" });
    changeState.sendChange(
      () => requestEmailChange(email).then(() => setWasCodeResent(true)),
      resendProblemFromApiError,
    );
  };

  return (
    <ChangeForm
      form={form}
      title={t("emailConfirmTitle")}
      intro={t(wasCodeResent ? "email.resent" : "email.codeSent", { email })}
      submitLabel={t("email.confirm")}
      afterSubmit={
        <>
          <p className="margin-top-3">
            <Button type="button" unstyled onClick={resendCode}>
              {t("email.resend")}
            </Button>
          </p>
          <p>
            <Button type="button" unstyled onClick={onUseDifferent}>
              {t("email.useDifferent")}
            </Button>
          </p>
        </>
      }
      problemsToFix={
        problemMessage ? [{ id: "code", message: problemMessage }] : []
      }
      failure={changeState.failure}
      isSaving={changeState.isSaving}
      onSave={confirmEmailWithCode}
    >
      <TextField
        id="code"
        autoComplete="one-time-code"
        inputMode="numeric"
        pattern="[0-9]{6}"
        maxLength={6}
        label={t("email.code")}
        error={problemMessage}
      />
    </ChangeForm>
  );
}

/**
 * The PA changes their email in two steps on one page: the new address, then the code emailed to
 * it. The address stays in the page's state, not the URL, so it isn't kept in the browser's history.
 */
function EmailChange() {
  const [newEmail, setNewEmail] = useState<string | null>(null);
  return newEmail ? (
    <EmailCodeForm email={newEmail} onUseDifferent={() => setNewEmail(null)} />
  ) : (
    <NewEmailForm onCodeSent={setNewEmail} />
  );
}

/** The PA changes their email, which they sign in with and the Commission and states write to, then goes back to their profile. */
export default function Page() {
  return (
    <ProtectedRoute>
      <ProfilePageFrame>
        <EmailChange />
      </ProfilePageFrame>
    </ProtectedRoute>
  );
}
