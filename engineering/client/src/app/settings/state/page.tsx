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
  loadStateSettingsAsCommission,
  saveStateSettingsAsCommission,
} from "src/lib/settings";

/**
 * Any state's settings, for the Commission: the state's form with its status in the compact
 * editable. The state is a query parameter because the site is built into fixed files, which
 * cannot have a page for each state in the path.
 */
function CommissionStateSettings({ stateCode }: { stateCode: string }) {
  const [settings, setSettings] = useState<StateSettings | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    loadStateSettingsAsCommission(stateCode)
      .then(setSettings)
      .catch(() => setFailed(true));
  }, [stateCode]);

  if (failed) return <LoadFailed />;
  if (!settings) return null;
  return (
    <StateSettingsForm
      isCommissionView
      settings={settings}
      onSave={(body) =>
        // The Commission's view of the form always sends the state's status in the compact.
        saveStateSettingsAsCommission(
          stateCode,
          body as CommissionStateSettingsUpdate,
        )
      }
    />
  );
}

/** Who may see the page: only the Commission, and only with a state to show. */
function StateSettingsPage() {
  const { t } = useTranslation("settings");
  const { user } = useCurrentUser();
  const stateCode = useSearchParams().get("code");
  if (!user) return null;
  let page = <CommissionStateSettings stateCode={stateCode ?? ""} />;
  if (portalFor(user.permissions) !== "commission") {
    page = (
      <AlertBanner type="info" slim>
        {t("errors.noAccessCommission")}
      </AlertBanner>
    );
  } else if (!stateCode) {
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
