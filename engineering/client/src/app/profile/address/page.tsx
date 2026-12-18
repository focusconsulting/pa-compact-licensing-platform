"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";

import ChangeForm, { type ChangeFailure } from "src/app/profile/ChangeForm";
import ProfilePageFrame from "src/app/profile/ProfilePageFrame";
import ProtectedRoute from "src/components/ProtectedRoute";
import ResidenceFields, {
  REQUIRED_RESIDENCE_FIELDS,
  type RequiredResidenceField,
  type ResidenceValues,
  residenceToSave,
  residenceValues,
} from "src/components/ResidenceFields";
import { ApiError } from "src/lib/apiError";
import { type State, loadStates } from "src/lib/application";
import { loadProfile, saveProfile } from "src/lib/profile";

function AddressChange() {
  const { t } = useTranslation(["profile", "application"]);
  const router = useRouter();
  const form = useForm<ResidenceValues>();
  const [states, setStates] = useState<State[] | null>(null);
  const [failure, setFailure] = useState<ChangeFailure | null>(null);
  const [saving, setSaving] = useState(false);
  const [fieldsToFix, setFieldsToFix] = useState<RequiredResidenceField[]>([]);

  useEffect(() => {
    Promise.all([loadProfile(), loadStates()])
      .then(([profile, loadedStates]) => {
        form.reset(residenceValues(profile));
        setStates(loadedStates);
      })
      .catch(() => setFailure("load"));
  }, [form]);

  const save = () => {
    const values = form.getValues();
    const empty = REQUIRED_RESIDENCE_FIELDS.filter(
      (field) => !String(values[field] ?? "").trim(),
    );
    setFieldsToFix(empty);
    setFailure(null);
    if (empty.length > 0) return;
    setSaving(true);
    saveProfile({ residence: residenceToSave(values) })
      .then(() => router.push("/profile?saved=address"))
      .catch((error: unknown) => {
        // The API answers 422 for an address it doesn't take, which trying again won't change.
        setFailure(
          error instanceof ApiError && error.code === "VALIDATION_ERROR"
            ? "addressRefused"
            : "save",
        );
        setSaving(false);
      });
  };

  if (!states && failure !== "load") return null;
  const fixMessage = (field: RequiredResidenceField) =>
    fieldsToFix.includes(field) ? t(`application:fix.${field}`) : undefined;
  return (
    <ChangeForm
      form={form}
      title={t("addressTitle")}
      // Rule 3 §3.4(a)(3): the PA consents to service of process by mail at this address.
      intro={t("addressIntro")}
      fixes={fieldsToFix.map((field) => ({
        id: field,
        message: t(`application:fix.${field}`),
      }))}
      failure={failure}
      saving={saving}
      onSave={save}
    >
      <ResidenceFields
        onItsOwnPage
        className="margin-top-3"
        states={states ?? []}
        errors={Object.fromEntries(
          REQUIRED_RESIDENCE_FIELDS.map((field) => [field, fixMessage(field)]),
        )}
      />
    </ChangeForm>
  );
}

/** The PA changes their primary residence address, then goes back to their profile. */
export default function Page() {
  return (
    <ProtectedRoute>
      <ProfilePageFrame>
        <AddressChange />
      </ProfilePageFrame>
    </ProtectedRoute>
  );
}
