"use client";

import { useTranslation } from "react-i18next";

import ProtectedRoute from "src/components/ProtectedRoute";
import { useCurrentUser } from "src/contexts/CurrentUserContext";
import { portalFor } from "src/lib/navigation";
import PaDashboard from "./PaDashboard";

/** Shows a PA their dashboard, and any other signed-in user their own account's details. */
function Dashboard() {
  const { t } = useTranslation("dashboard");
  const { user, error } = useCurrentUser();

  if (user && portalFor(user.permissions) === "pa") return <PaDashboard />;

  return (
    <div className="usa-section">
      <div className="grid-container">
        <h1>{t("heading")}</h1>
        {error && (
          <p className="text-red">
            {"key" in error ? t(`errors.${error.key}`) : error.detail}
          </p>
        )}
        {user && (
          <table className="usa-table usa-table--borderless">
            <tbody>
              <tr>
                <th scope="row">{t("name")}</th>
                <td>
                  {[user.given_name, user.family_name]
                    .filter(Boolean)
                    .join(" ") || t("noName")}
                </td>
              </tr>
              <tr>
                <th scope="row">{t("email")}</th>
                <td>{user.email}</td>
              </tr>
              <tr>
                <th scope="row">{t("role")}</th>
                <td>{user.role}</td>
              </tr>
              {user.state_code && (
                <tr>
                  <th scope="row">{t("state")}</th>
                  <td>{user.state_code}</td>
                </tr>
              )}
              <tr>
                <th scope="row">{t("status")}</th>
                <td>{user.is_active ? t("active") : t("inactive")}</td>
              </tr>
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}

/** The signed-in user's dashboard; signed-out visitors are sent to sign in. */
export default function DashboardPage() {
  return (
    <ProtectedRoute>
      <Dashboard />
    </ProtectedRoute>
  );
}
