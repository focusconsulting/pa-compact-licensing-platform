"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import LoadFailed from "src/app/settings/LoadFailed";
import AlertBanner from "src/components/AlertBanner";
import ProtectedRoute from "src/components/ProtectedRoute";
import StateSettingsForm from "src/components/StateSettingsForm";
import { useCurrentUser } from "src/contexts/CurrentUserContext";
import { portalFor } from "src/lib/navigation";
import {
  type CommissionStateSettingsUpdate,
  type StateSettings,
  loadAnyStateSettings,
  saveAnyStateSettings,
} from "src/lib/settings";

/**
 * Any state's settings, for the Commission: the state's form with its standing editable.
 * The state is a query parameter because the site is a static export.
 */
function CommissionStateSettings({ code }: { code: string }) {
  const [settings, setSettings] = useState<StateSettings | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    loadAnyStateSettings(code)
      .then(setSettings)
      .catch(() => setFailed(true));
  }, [code]);

  if (failed) return <LoadFailed />;
  if (!settings) return null;
  return (
    <StateSettingsForm
      commission
      settings={settings}
      onSave={(body) =>
        // The Commission's view of the form always sends the state's standing.
        saveAnyStateSettings(code, body as CommissionStateSettingsUpdate)
      }
    />
  );
}

/** Who may see the page: only the Commission, and only with a state to show. */
function StateSettingsPage() {
  const { t } = useTranslation("settings");
  const { user } = useCurrentUser();
  const code = useSearchParams().get("code");
  if (!user) return null;
  let page = <CommissionStateSettings code={code ?? ""} />;
  if (portalFor(user.permissions) !== "commission") {
    page = (
      <AlertBanner type="info" slim>
        {t("errors.noAccessCommission")}
      </AlertBanner>
    );
  } else if (!code) {
    page = <LoadFailed />;
  }
  return (
    <div className="usa-section">
      <div className="grid-container">
        <div className="grid-row">
          <div className="grid-col-12 desktop:grid-col-8">{page}</div>
        </div>
      </div>
    </div>
  );
}

/** A state's settings as the Commission edits them. */
export default function Page() {
  return (
    <ProtectedRoute>
      <Suspense>
        <StateSettingsPage />
      </Suspense>
    </ProtectedRoute>
  );
}
