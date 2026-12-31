"use client";

import { useRouter } from "next/navigation";
import { useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";

import ChangeForm from "src/app/profile/ChangeForm";
import ProfilePageFrame from "src/app/profile/ProfilePageFrame";
import { useChangeFormState } from "src/app/profile/useChangeFormState";
import ProtectedRoute from "src/components/ProtectedRoute";
import { TextField } from "src/components/TextField";
import { changePassword, cognitoErrorCode } from "src/lib/auth";

/** What the person typed in each field of the form. */
type PasswordFormValues = {
  currentPassword: string;
  newPassword: string;
  confirmPassword: string;
};

/** The ID of the input each problem is shown at. A problem is something to fix before the password changes. */
const INPUT_ID_FOR_PROBLEM = {
  currentPassword: "currentPassword",
  currentPasswordIncorrect: "currentPassword",
  tooManyAttempts: "currentPassword",
  newPassword: "newPassword",
  newPasswordRejected: "newPassword",
  passwordsDoNotMatch: "confirmPassword",
} as const satisfies Record<string, keyof PasswordFormValues>;

type PasswordProblem = keyof typeof INPUT_ID_FOR_PROBLEM;

/** The problem shown for each error code Cognito gives when it refuses to change the password. */
const PROBLEM_FOR_COGNITO_ERROR: Partial<Record<string, PasswordProblem>> = {
  NotAuthorizedException: "currentPasswordIncorrect",
  InvalidPasswordException: "newPasswordRejected",
  LimitExceededException: "tooManyAttempts",
};

/** Returns the problem to show for `error`, which Cognito raised, or undefined for an error with no problem of its own. */
const passwordProblemFromCognitoError = (error: unknown) =>
  PROBLEM_FOR_COGNITO_ERROR[cognitoErrorCode(error) ?? ""];

/** Returns the first problem with the form's `values` that can be found without asking Cognito, or null when there is none. */
function findPasswordProblemBeforeSending(
  values: PasswordFormValues,
): PasswordProblem | null {
  if (!values.currentPassword) return "currentPassword";
  if (!values.newPassword) return "newPassword";
  if (values.newPassword !== values.confirmPassword)
    return "passwordsDoNotMatch";
  return null;
}

/** The form where the signed-in person types their current password and a new one twice. */
function PasswordChange() {
  const { t } = useTranslation("profile");
  const router = useRouter();
  const form = useForm<PasswordFormValues>();
  const changeState = useChangeFormState<PasswordProblem>();

  /** Shows the first problem with what was typed, or asks Cognito to change the password and then goes back to the profile. */
  const validateThenChangePassword = () => {
    const values = form.getValues();
    const problem = findPasswordProblemBeforeSending(values);
    if (problem) {
      changeState.setProblem(problem);
      return;
    }
    changeState.sendChange(
      () =>
        changePassword(values.currentPassword, values.newPassword).then(() =>
          router.push("/profile?saved=password"),
        ),
      passwordProblemFromCognitoError,
    );
  };

  /** Returns the message to show at `field`, or undefined when the problem found is not shown there. */
  const errorMessageForField = (field: keyof PasswordFormValues) =>
    changeState.problem && INPUT_ID_FOR_PROBLEM[changeState.problem] === field
      ? t(`fix.${changeState.problem}`)
      : undefined;

  return (
    <ChangeForm
      form={form}
      title={t("passwordTitle")}
      problemsToFix={
        changeState.problem
          ? [
              {
                id: INPUT_ID_FOR_PROBLEM[changeState.problem],
                message: t(`fix.${changeState.problem}`),
              },
            ]
          : []
      }
      failure={changeState.failure}
      isSaving={changeState.isSaving}
      onSave={validateThenChangePassword}
    >
      <TextField
        id="currentPassword"
        type="password"
        autoComplete="current-password"
        label={t("password.current")}
        error={errorMessageForField("currentPassword")}
      />
      <TextField
        id="newPassword"
        type="password"
        autoComplete="new-password"
        label={t("password.new")}
        hint={t("password.hint")}
        error={errorMessageForField("newPassword")}
      />
      <TextField
        id="confirmPassword"
        type="password"
        autoComplete="new-password"
        label={t("password.confirm")}
        error={errorMessageForField("confirmPassword")}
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
