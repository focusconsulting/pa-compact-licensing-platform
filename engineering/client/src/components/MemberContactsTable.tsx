import type { TFunction } from "i18next";
import { useTranslation } from "react-i18next";

import DataTable, { type Column } from "src/components/DataTable";
import type { MemberContact } from "src/lib/settings";

function columnsFor(t: TFunction<"settings">): Column<MemberContact>[] {
  return [
    { key: "state", header: t("contacts.state"), cell: (m) => m.state_name },
    {
      key: "contact",
      header: t("contacts.contact"),
      cell: (m) => m.contact?.name ?? t("contacts.none"),
    },
    {
      key: "email",
      header: t("contacts.email"),
      cell: (m) =>
        m.contact && (
          <a className="usa-link" href={`mailto:${m.contact.email}`}>
            {m.contact.email}
          </a>
        ),
    },
    {
      key: "phone",
      header: t("contacts.phone"),
      cell: (m) => m.contact?.phone,
    },
  ];
}

/** Every member state's contact for other states (ST3), or "No contact added yet". */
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
      columns={columnsFor(t)}
    />
  );
}
