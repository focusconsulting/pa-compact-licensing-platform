"use client";

import { useRouter } from "next/navigation";
import { useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";

import ChangeForm from "src/app/profile/ChangeForm";
import ProfilePageFrame from "src/app/profile/ProfilePageFrame";
import { useChange } from "src/app/profile/useChange";
import ProtectedRoute from "src/components/ProtectedRoute";
import { TextField } from "src/components/TextField";
import { changePassword, cognitoErrorCode } from "src/lib/auth";

type PasswordValues = {
  currentPassword: string;
  newPassword: string;
  confirmPassword: string;
};

/** What to fix before the password changes, each shown at the field it names. */
const FIELD_OF_FIX = {
  currentPassword: "currentPassword",
  currentPasswordIncorrect: "currentPassword",
  tooManyAttempts: "currentPassword",
  newPassword: "newPassword",
  newPasswordRejected: "newPassword",
  passwordsDoNotMatch: "confirmPassword",
} as const satisfies Record<string, keyof PasswordValues>;

type PasswordFix = keyof typeof FIELD_OF_FIX;

const FIX_OF_COGNITO_ERROR: Partial<Record<string, PasswordFix>> = {
  NotAuthorizedException: "currentPasswordIncorrect",
  InvalidPasswordException: "newPasswordRejected",
  LimitExceededException: "tooManyAttempts",
};

const cognitoFixFor = (error: unknown) =>
  FIX_OF_COGNITO_ERROR[cognitoErrorCode(error) ?? ""];

/** The first thing to fix in the form as filled in, before asking Cognito. */
function fixBeforeSending(values: PasswordValues): PasswordFix | null {
  if (!values.currentPassword) return "currentPassword";
  if (!values.newPassword) return "newPassword";
  if (values.newPassword !== values.confirmPassword)
    return "passwordsDoNotMatch";
  return null;
}

function PasswordChange() {
  const { t } = useTranslation("profile");
  const router = useRouter();
  const form = useForm<PasswordValues>();
  const change = useChange<PasswordFix>();

  const save = () => {
    const values = form.getValues();
    const fix = fixBeforeSending(values);
    if (fix) {
      change.setFix(fix);
      return;
    }
    change.send(
      () =>
        changePassword(values.currentPassword, values.newPassword).then(() =>
          router.push("/profile?saved=password"),
        ),
      cognitoFixFor,
    );
  };

  const errorAt = (field: keyof PasswordValues) =>
    change.fix && FIELD_OF_FIX[change.fix] === field
      ? t(`fix.${change.fix}`)
      : undefined;

  return (
    <ChangeForm
      form={form}
      title={t("passwordTitle")}
      fixes={
        change.fix
          ? [{ id: FIELD_OF_FIX[change.fix], message: t(`fix.${change.fix}`) }]
          : []
      }
      failure={change.failure}
      saving={change.saving}
      onSave={save}
    >
      <TextField
        id="currentPassword"
        type="password"
        autoComplete="current-password"
        label={t("password.current")}
        error={errorAt("currentPassword")}
      />
      <TextField
        id="newPassword"
        type="password"
        autoComplete="new-password"
        label={t("password.new")}
        hint={t("password.hint")}
        error={errorAt("newPassword")}
      />
      <TextField
        id="confirmPassword"
        type="password"
        autoComplete="new-password"
        label={t("password.confirm")}
        error={errorAt("confirmPassword")}
      />
    </ChangeForm>
  );
}

/** The signed-in person changes their password, then goes back to their profile. */
export default function Page() {
  return (
    <ProtectedRoute>
      <ProfilePageFrame>
        <PasswordChange />
      </ProfilePageFrame>
    </ProtectedRoute>
  );
}
