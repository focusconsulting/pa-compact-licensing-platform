"use client";

import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import LoadFailed from "src/app/settings/LoadFailed";
import AlertBanner from "src/components/AlertBanner";
import ProtectedRoute from "src/components/ProtectedRoute";
import StateSettingsForm from "src/components/StateSettingsForm";
import { useCurrentUser } from "src/contexts/CurrentUserContext";
import {
  type StateSettings,
  loadStateSettings,
  saveStateSettings,
} from "src/lib/settings";

/** A state administrator's own state's settings (ST2). */
function OwnStateSettings({ code }: { code: string }) {
  const [settings, setSettings] = useState<StateSettings | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    loadStateSettings(code)
      .then(setSettings)
      .catch(() => setFailed(true));
  }, [code]);

  if (failed) return <LoadFailed />;
  if (!settings) return null;
  return (
    <StateSettingsForm
      settings={settings}
      onSave={(body) => saveStateSettings(code, body)}
    />
  );
}

function Settings() {
  const { t } = useTranslation("settings");
  const { user } = useCurrentUser();
  if (!user) return null;
  const page =
    user.state_code && user.permissions.includes("admin") ? (
      <OwnStateSettings code={user.state_code} />
    ) : (
      <AlertBanner type="info" slim>
        {t("errors.noAccess")}
      </AlertBanner>
    );
  return (
    <div className="usa-section">
      <div className="grid-container">
        <div className="grid-row">
          <div className="grid-col-12 desktop:grid-col-10">{page}</div>
        </div>
      </div>
    </div>
  );
}

/** Settings: a state administrator's own state. */
export default function Page() {
  return (
    <ProtectedRoute>
      <Settings />
    </ProtectedRoute>
  );
}
