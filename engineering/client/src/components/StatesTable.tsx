import { ModalToggleButton, type ModalRef } from "@trussworks/react-uswds";
import type { TFunction } from "i18next";
import Link from "next/link";
import { RefObject, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import ConfirmModal from "src/components/ConfirmModal";
import DataTable, { type Column } from "src/components/DataTable";
import { formatDate } from "src/lib/dates";
import type { StateStatus } from "src/lib/settings";

function canBeSql(t: TFunction<"settings">, state: StateStatus) {
  if (state.can_be_sql) return t("states.yes");
  if (state.can_be_sql_note)
    return t("states.notYet", { note: state.can_be_sql_note });
  return t("states.no");
}

function columnsFor(
  t: TFunction<"settings">,
  modalRef: RefObject<ModalRef | null>,
  ask: (state: StateStatus) => void,
): Column<StateStatus>[] {
  return [
    { key: "state", header: t("states.state"), cell: (state) => state.name },
    {
      key: "memberSince",
      header: t("states.memberSince"),
      cell: (state) =>
        state.member_effective_on && formatDate(state.member_effective_on),
    },
    {
      key: "live",
      header: t("states.live"),
      cell: (state) => {
        if (state.is_live) return t("states.isLive");
        // A state goes live only once it can be a state of qualifying license.
        if (!state.can_be_sql) return t("states.notLive");
        return (
          <ModalToggleButton
            modalRef={modalRef}
            opener
            outline
            onClick={() => ask(state)}
          >
            {t("states.makeLive", { state: state.name })}
          </ModalToggleButton>
        );
      },
    },
    {
      key: "canBeSql",
      header: t("states.canBeSql"),
      cell: (state) => canBeSql(t, state),
    },
    {
      key: "settings",
      header: t("states.settings"),
      cell: (state) => (
        <Link className="usa-link" href={`/settings/state?code=${state.code}`}>
          {t("states.edit", { state: state.name })}
        </Link>
      ),
    },
  ];
}

export interface StatesTableProps {
  /** The member states, by name. */
  states: StateStatus[];
  /** Makes a state live once the Commission confirms. */
  onMakeLive: (state: StateStatus) => void;
}

/**
 * Every member state and what PAs can do there, with "Make {state} live" behind a
 * confirmation, since going live can't be undone.
 */
export default function StatesTable({ states, onMakeLive }: StatesTableProps) {
  const { t } = useTranslation("settings");
  const modalRef = useRef<ModalRef>(null);
  const [confirming, setConfirming] = useState<StateStatus | null>(null);
  const name = confirming?.name;
  return (
    <>
      <DataTable
        caption={t("states.caption")}
        rowKey={(state) => state.code}
        rows={states}
        columns={columnsFor(t, modalRef, setConfirming)}
      />
      <ConfirmModal
        id="make-live"
        modalRef={modalRef}
        heading={t("states.confirmHeading", { state: name })}
        confirmLabel={t("states.makeLive", { state: name })}
        onConfirm={() => confirming && onMakeLive(confirming)}
      >
        {t("states.confirmBody", { state: name })}
      </ConfirmModal>
    </>
  );
}
