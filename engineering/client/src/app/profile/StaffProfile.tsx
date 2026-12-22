import { useTranslation } from "react-i18next";

import SummaryRow from "src/app/profile/SummaryRow";
import type { CurrentUser } from "src/contexts/CurrentUserContext";

/**
 * A staff member's profile: their name and email, which only an administrator changes, and their
 * password, which they change themselves.
 */
export default function StaffProfile({ user }: { user: CurrentUser }) {
  const { t } = useTranslation("profile");
  const name = [user.given_name, user.family_name].filter(Boolean).join(" ");
  return (
    <>
      <dl>
        <SummaryRow label={t("staff.name")} value={name || t("staff.noName")} />
        <SummaryRow
          label={t("signIn.email")}
          value={user.email}
          hint={t("staff.emailUse")}
        />
      </dl>
      <p>{t("staff.askAdministrator")}</p>
      <dl>
        <SummaryRow
          label={t("signIn.password")}
          value={t("signIn.passwordValue")}
          linkHref="/profile/password"
          linkLabel={t("change")}
        />
      </dl>
    </>
  );
}
