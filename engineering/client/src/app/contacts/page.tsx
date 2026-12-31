"use client";

import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import AlertBanner from "src/components/AlertBanner";
import MemberContactsTable from "src/components/MemberContactsTable";
import PageHeading from "src/components/PageHeading";
import ProtectedRoute from "src/components/ProtectedRoute";
import { useCurrentUser } from "src/contexts/CurrentUserContext";
import {
  type MemberContactsOutcome,
  loadMemberContacts,
} from "src/lib/settings";

/** Every member state's contact for other states, for staff in member states and the Commission. */
function Contacts() {
  const { t } = useTranslation("settings");
  const { user } = useCurrentUser();
  const [outcome, setOutcome] = useState<MemberContactsOutcome | null>(null);

  useEffect(() => {
    setOutcome(null);
    if (!user) return undefined;
    // A load for a user who has since changed must not overwrite the newer one.
    let isLatestRequest = true;
    void loadMemberContacts(user).then((result) => {
      if (isLatestRequest) setOutcome(result);
    });
    return () => {
      isLatestRequest = false;
    };
  }, [user]);

  return (
    <div className="usa-section">
      <div className="grid-container">
        <PageHeading title={t("contacts.title")} intro={t("contacts.intro")} />
        {outcome?.kind === "loaded" && (
          <MemberContactsTable members={outcome.members} />
        )}
        {outcome?.kind === "notMember" && (
          <AlertBanner type="info" heading={t("contacts.notMember.heading")}>
            {t("contacts.notMember.body")}
          </AlertBanner>
        )}
        {outcome?.kind === "notStaff" && (
          <AlertBanner type="info" heading={t("contacts.notStaff.heading")}>
            {t("contacts.notStaff.body")}
          </AlertBanner>
        )}
        {outcome?.kind === "failed" && (
          <AlertBanner type="error" heading={t("errors.heading")}>
            {t("contacts.loadFailed")}
          </AlertBanner>
        )}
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
