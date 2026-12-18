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
type PhoneFix = "phone" | "phoneInvalid";

function PhoneChange() {
  const { t } = useTranslation("profile");
  const router = useRouter();
  const form = useForm<{ phone: string }>();
  const [loaded, setLoaded] = useState(false);
  const [failure, setFailure] = useState<ChangeFailure | null>(null);
  const [saving, setSaving] = useState(false);
  const [fix, setFix] = useState<PhoneFix | null>(null);

  useEffect(() => {
    loadProfile()
      .then((profile) => {
        form.reset({ phone: profile.phone ? formatPhone(profile.phone) : "" });
        setLoaded(true);
      })
      .catch(() => setFailure("load"));
  }, [form]);

  const save = () => {
    const phone = form.getValues("phone").trim();
    setFix(phone ? null : "phone");
    setFailure(null);
    if (!phone) return;
    setSaving(true);
    saveProfile({ phone })
      .then(() => router.push("/profile?saved=phone"))
      .catch((error: unknown) => {
        // The API decides what is a US phone number, and answers 422 for one it doesn't take.
        if (error instanceof ApiError && error.code === "VALIDATION_ERROR")
          setFix("phoneInvalid");
        else setFailure("save");
        setSaving(false);
      });
  };

  if (!loaded && failure !== "load") return null;
  return (
    <ChangeForm
      form={form}
      title={t("phoneTitle")}
      fixes={fix ? [{ id: "phone", message: t(`fix.${fix}`) }] : []}
      failure={failure}
      saving={saving}
      onSave={save}
    >
      <TextField
        id="phone"
        type="tel"
        autoComplete="tel"
        label={t("phone.label")}
        hint={t("phone.hint")}
        error={fix ? t(`fix.${fix}`) : undefined}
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
