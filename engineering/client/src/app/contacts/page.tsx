"use client";

import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import AlertBanner from "src/components/AlertBanner";
import MemberContactsTable from "src/components/MemberContactsTable";
import PageHeading from "src/components/PageHeading";
import ProtectedRoute from "src/components/ProtectedRoute";
import { useCurrentUser } from "src/contexts/CurrentUserContext";
import { type MemberContact, loadMemberContacts } from "src/lib/settings";

/** Every member state's contact (ST3), for staff in member states and the Commission. */
function Contacts() {
  const { t } = useTranslation("settings");
  const { user } = useCurrentUser();
  const [members, setMembers] = useState<MemberContact[] | null>(null);
  const [failed, setFailed] = useState(false);
  const stateCode = user?.state_code;

  useEffect(() => {
    if (!user) return;
    loadMemberContacts(stateCode)
      .then(setMembers)
      .catch(() => setFailed(true));
  }, [user, stateCode]);

  return (
    <div className="usa-section">
      <div className="grid-container">
        <PageHeading title={t("contacts.title")} intro={t("contacts.intro")} />
        {failed && (
          <AlertBanner type="error" heading={t("errors.heading")}>
            {t("errors.load")}
          </AlertBanner>
        )}
        {members && <MemberContactsTable members={members} />}
      </div>
    </div>
  );
}

/** The state contacts directory. */
export default function Page() {
  return (
    <ProtectedRoute>
      <Contacts />
    </ProtectedRoute>
  );
}
