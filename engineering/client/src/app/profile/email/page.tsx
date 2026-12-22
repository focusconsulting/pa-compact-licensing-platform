"use client";

import { Button } from "@trussworks/react-uswds";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";

import ChangeForm from "src/app/profile/ChangeForm";
import ProfilePageFrame from "src/app/profile/ProfilePageFrame";
import { apiErrorFix, useChange } from "src/app/profile/useChange";
import ProtectedRoute from "src/components/ProtectedRoute";
import { TextField } from "src/components/TextField";
import { confirmEmailChange, requestEmailChange } from "src/lib/profile";

/** What is wrong with the new address, or why no code was sent to it. */
type EmailFix = "email" | "emailInvalid" | "emailRateLimited";

/** What is wrong with the code, or why the change can't be finished with it. */
type CodeFix =
  "code" | "codeFormat" | "codeInvalid" | "codeCancelled" | "emailTaken";

// The API refuses a code that is not six digits with 422 VALIDATION_ERROR, so the page checks first.
const SIX_DIGITS = /^\d{6}$/;

// The API answers 422 both for an address that isn't one and for the PA's current address.
const emailFixFor = apiErrorFix<EmailFix>({
  VALIDATION_ERROR: "emailInvalid",
  RATE_LIMITED: "emailRateLimited",
});

// A 404 means no request is waiting: the fifth wrong code or a newer request cancelled it. When
// another account has the new address, no code is sent and every code gets CODE_INVALID, so the
// page says the same for a taken address as for a wrong code, and points the PA to the email.
const codeFixFor = apiErrorFix<CodeFix>({
  VALIDATION_ERROR: "codeFormat",
  CODE_INVALID: "codeInvalid",
  NOT_FOUND: "codeCancelled",
  USER_EXISTS: "emailTaken",
});

// Asking for a new code goes to the same address the API already accepted, so only the limit applies.
const resendFixFor = apiErrorFix<"emailRateLimited">({
  RATE_LIMITED: "emailRateLimited",
});

function NewEmail({ onCodeSent }: { onCodeSent: (email: string) => void }) {
  const { t } = useTranslation("profile");
  const form = useForm<{ email: string }>();
  const change = useChange<EmailFix>();

  const sendCode = () => {
    const email = form.getValues("email").trim();
    if (!email) {
      change.setFix("email");
      return;
    }
    change.send(
      () => requestEmailChange(email).then(() => onCodeSent(email)),
      emailFixFor,
    );
  };

  return (
    <ChangeForm
      form={form}
      title={t("emailTitle")}
      intro={t("email.intro")}
      submitLabel={t("email.sendCode")}
      fixes={
        change.fix ? [{ id: "email", message: t(`fix.${change.fix}`) }] : []
      }
      failure={change.failure}
      saving={change.saving}
      onSave={sendCode}
    >
      <TextField
        id="email"
        type="email"
        autoComplete="email"
        label={t("email.label")}
        error={change.fix ? t(`fix.${change.fix}`) : undefined}
      />
    </ChangeForm>
  );
}

function EmailCode({
  email,
  onUseDifferent,
}: {
  email: string;
  onUseDifferent: () => void;
}) {
  const { t } = useTranslation("profile");
  const router = useRouter();
  const form = useForm<{ code: string }>();
  const change = useChange<CodeFix | "emailRateLimited">();
  const fixMessage = change.fix ? t(`fix.${change.fix}`, { email }) : undefined;
  const [resent, setResent] = useState(false);

  const confirm = () => {
    const code = form.getValues("code").trim();
    if (!code) {
      change.setFix("code");
      return;
    }
    if (!SIX_DIGITS.test(code)) {
      change.setFix("codeFormat");
      return;
    }
    change.send(
      () =>
        confirmEmailChange(code).then(() =>
          router.push("/profile?saved=email"),
        ),
      codeFixFor,
    );
  };

  const resend = () => {
    setResent(false);
    form.reset({ code: "" });
    change.send(
      () => requestEmailChange(email).then(() => setResent(true)),
      resendFixFor,
    );
  };

  return (
    <ChangeForm
      form={form}
      title={t("emailConfirmTitle")}
      intro={t(resent ? "email.resent" : "email.codeSent", { email })}
      submitLabel={t("email.confirm")}
      afterSubmit={
        <>
          <p className="margin-top-3">
            <Button type="button" unstyled onClick={resend}>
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
      fixes={fixMessage ? [{ id: "code", message: fixMessage }] : []}
      failure={change.failure}
      saving={change.saving}
      onSave={confirm}
    >
      <TextField
        id="code"
        autoComplete="one-time-code"
        inputMode="numeric"
        pattern="[0-9]{6}"
        maxLength={6}
        label={t("email.code")}
        error={fixMessage}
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
    <EmailCode email={newEmail} onUseDifferent={() => setNewEmail(null)} />
  ) : (
    <NewEmail onCodeSent={setNewEmail} />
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
