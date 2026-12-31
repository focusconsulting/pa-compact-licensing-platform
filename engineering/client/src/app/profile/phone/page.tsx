"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";

import ChangeForm, { type ChangeFailure } from "src/app/profile/ChangeForm";
import ProfilePageFrame from "src/app/profile/ProfilePageFrame";
import ProtectedRoute from "src/components/ProtectedRoute";
import { TextField } from "src/components/TextField";
import { ApiError } from "src/lib/apiError";
import { formatPhone, loadProfile, saveProfile } from "src/lib/profile";

/** What is wrong with the phone number: left empty, or not one the API takes as a US number. */
type PhoneProblem = "phone" | "phoneInvalid";

/** The form where the PA types their phone number, starting with the one saved. */
function PhoneChange() {
  const { t } = useTranslation("profile");
  const router = useRouter();
  const form = useForm<{ phone: string }>();
  const [isLoaded, setIsLoaded] = useState(false);
  const [failure, setFailure] = useState<ChangeFailure | null>(null);
  const [isSaving, setIsSaving] = useState(false);
  const [problem, setProblem] = useState<PhoneProblem | null>(null);

  useEffect(() => {
    loadProfile()
      .then((profile) => {
        form.reset({ phone: profile.phone ? formatPhone(profile.phone) : "" });
        setIsLoaded(true);
      })
      .catch(() => setFailure("load"));
  }, [form]);

  /** Saves the number typed, unless it is empty, then goes back to the profile. Shows a problem for a number the API does not take. */
  const validateThenSavePhone = () => {
    const phone = form.getValues("phone").trim();
    setProblem(phone ? null : "phone");
    setFailure(null);
    if (!phone) return;
    setIsSaving(true);
    saveProfile({ phone })
      .then(() => router.push("/profile?saved=phone"))
      .catch((error: unknown) => {
        // The API decides what is a US phone number, and gives a validation error for one it doesn't take.
        if (error instanceof ApiError && error.code === "VALIDATION_ERROR")
          setProblem("phoneInvalid");
        else setFailure("save");
        setIsSaving(false);
      });
  };

  if (!isLoaded && failure !== "load") return null;
  return (
    <ChangeForm
      form={form}
      title={t("phoneTitle")}
      problemsToFix={
        problem ? [{ id: "phone", message: t(`fix.${problem}`) }] : []
      }
      failure={failure}
      isSaving={isSaving}
      onSave={validateThenSavePhone}
    >
      <TextField
        id="phone"
        type="tel"
        autoComplete="tel"
        label={t("phone.label")}
        hint={t("phone.hint")}
        error={problem ? t(`fix.${problem}`) : undefined}
      />
    </ChangeForm>
  );
}

/** The PA changes their phone number, then goes back to their profile. */
export default function Page() {
  return (
    <ProtectedRoute>
      <ProfilePageFrame>
        <PhoneChange />
      </ProfilePageFrame>
    </ProtectedRoute>
  );
}
