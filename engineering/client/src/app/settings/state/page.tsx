"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";

import LoadFailed from "src/app/settings/LoadFailed";
import ProtectedRoute from "src/components/ProtectedRoute";
import StateSettingsForm from "src/components/StateSettingsForm";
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
function CommissionStateSettings() {
  const code = useSearchParams().get("code") ?? "";
  const [settings, setSettings] = useState<StateSettings | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    loadAnyStateSettings(code)
      .then(setSettings)
      .catch(() => setFailed(true));
  }, [code]);

  return (
    <div className="usa-section">
      <div className="grid-container">
        <div className="grid-row">
          <div className="grid-col-12 desktop:grid-col-8">
            {failed && <LoadFailed />}
            {settings && (
              <StateSettingsForm
                commission
                settings={settings}
                onSave={(body) =>
                  // The Commission's view of the form always sends the state's standing.
                  saveAnyStateSettings(
                    code,
                    body as CommissionStateSettingsUpdate,
                  )
                }
              />
            )}
          </div>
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
        <CommissionStateSettings />
      </Suspense>
    </ProtectedRoute>
  );
}
