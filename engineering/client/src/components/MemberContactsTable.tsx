import type { TFunction } from "i18next";
import { useTranslation } from "react-i18next";

import DataTable, { type Column } from "src/components/DataTable";
import type { MemberContact } from "src/lib/settings";

/** Returns the columns of the table of member states' contacts: the state, then its contact's name, email and phone. */
function memberContactsColumns(
  t: TFunction<"settings">,
): Column<MemberContact>[] {
  return [
    {
      key: "state",
      header: t("contacts.state"),
      cell: (member) => member.state_name,
    },
    {
      key: "contact",
      header: t("contacts.contact"),
      cell: (member) => member.contact?.name ?? t("contacts.none"),
    },
    {
      key: "email",
      header: t("contacts.email"),
      cell: (member) =>
        member.contact && (
          <a className="usa-link" href={`mailto:${member.contact.email}`}>
            {member.contact.email}
          </a>
        ),
    },
    {
      key: "phone",
      header: t("contacts.phone"),
      cell: (member) => member.contact?.phone,
    },
  ];
}

/** Every member state's contact for other states, or "No contact added yet". */
export default function MemberContactsTable({
  members,
}: {
  members: MemberContact[];
}) {
  const { t } = useTranslation("settings");
  return (
    <DataTable
      caption={t("contacts.caption")}
      rowKey={(member) => member.state_code}
      rows={members}
      columns={memberContactsColumns(t)}
    />
  );
}
