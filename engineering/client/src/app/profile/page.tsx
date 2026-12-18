"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import PaProfile from "src/app/profile/PaProfile";
import ProfilePageFrame from "src/app/profile/ProfilePageFrame";
import AlertBanner from "src/components/AlertBanner";
import PageHeading from "src/components/PageHeading";
import ProtectedRoute from "src/components/ProtectedRoute";
import {
  type QualifyingLicense,
  type State,
  loadDashboard,
  loadStates,
} from "src/lib/application";
import { type Profile, loadProfile } from "src/lib/profile";

/** The details a change page saved, which it names in `?saved=` on its way back here. */
const SAVED_DETAILS = ["address", "phone", "email", "password"] as const;

function SavedAlert() {
  const { t } = useTranslation("profile");
  const savedParameter = useSearchParams().get("saved");
  const saved = SAVED_DETAILS.find((detail) => detail === savedParameter);
  if (!saved) return null;
  return (
    <AlertBanner type="success" slim>
      {t(`saved.${saved}`)}
    </AlertBanner>
  );
}

function ProfilePage() {
  const { t } = useTranslation("profile");
  const [loaded, setLoaded] = useState<{
    profile: Profile;
    license: QualifyingLicense | null;
    states: State[];
  } | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    Promise.all([loadProfile(), loadDashboard(), loadStates()])
      .then(([profile, dashboard, states]) =>
        setLoaded({ profile, license: dashboard.qualifying_license, states }),
      )
      .catch(() => setFailed(true));
  }, []);

  return (
    <ProfilePageFrame>
      <PageHeading title={t("title")} />
      <SavedAlert />
      {failed && (
        <AlertBanner type="error" heading={t("errors.heading")}>
          {t("errors.load")}
        </AlertBanner>
      )}
      {loaded && (
        <PaProfile
          profile={loaded.profile}
          license={loaded.license}
          states={loaded.states}
        />
      )}
    </ProfilePageFrame>
  );
}

/** "Your profile": a PA's sign-in and contact details, and what their state verified. */
export default function Page() {
  return (
    <ProtectedRoute>
      <Suspense>
        <ProfilePage />
      </Suspense>
    </ProtectedRoute>
  );
}
