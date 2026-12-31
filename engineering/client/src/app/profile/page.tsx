"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import PaProfile from "src/app/profile/PaProfile";
import ProfilePageFrame from "src/app/profile/ProfilePageFrame";
import StaffProfile from "src/app/profile/StaffProfile";
import AlertBanner from "src/components/AlertBanner";
import PageHeading from "src/components/PageHeading";
import ProtectedRoute from "src/components/ProtectedRoute";
import { useCurrentUser } from "src/contexts/CurrentUserContext";
import {
  type QualifyingLicense,
  type State,
  loadDashboard,
  loadStates,
} from "src/lib/application";
import { portalFor } from "src/lib/navigation";
import { type Profile, loadProfile } from "src/lib/profile";

/** The details a change page saved, which it names in `?saved=` on its way back here. */
const SAVED_DETAILS = ["address", "phone", "email", "password"] as const;

/** A banner that says which detail was just saved, when the address names one in `?saved=`. */
function SavedAlert() {
  const { t } = useTranslation("profile");
  const savedParameter = useSearchParams().get("saved");
  const savedDetail = SAVED_DETAILS.find((detail) => detail === savedParameter);
  if (!savedDetail) return null;
  return (
    <AlertBanner type="success" slim>
      {t(`saved.${savedDetail}`)}
    </AlertBanner>
  );
}

/** A banner that says the profile could not be loaded. */
function LoadFailed() {
  const { t } = useTranslation("profile");
  return (
    <AlertBanner type="error" heading={t("errors.heading")}>
      {t("errors.load")}
    </AlertBanner>
  );
}

/** Loads the PA's profile, the license their state verified, and the names of the states. */
function PaProfileLoader() {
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

  if (failed) return <LoadFailed />;
  if (!loaded) return null;
  return (
    <PaProfile
      profile={loaded.profile}
      license={loaded.license}
      states={loaded.states}
    />
  );
}

/** The profile of the signed-in user: a PA's or a staff member's, or a banner when the user could not be loaded. */
function ProfilePage() {
  const { t } = useTranslation("profile");
  const { user, error } = useCurrentUser();
  let profileDetails = null;
  if (error) profileDetails = <LoadFailed />;
  else if (user && portalFor(user.permissions) === "pa")
    profileDetails = <PaProfileLoader />;
  else if (user) profileDetails = <StaffProfile user={user} />;

  return (
    <ProfilePageFrame>
      <PageHeading title={t("title")} />
      <SavedAlert />
      {profileDetails}
    </ProfilePageFrame>
  );
}

/** "Your profile": for a PA, their sign-in and contact details and what their state verified; for staff, their name, email, and password. */
export default function Page() {
  return (
    <ProtectedRoute>
      <Suspense>
        <ProfilePage />
      </Suspense>
    </ProtectedRoute>
  );
}
