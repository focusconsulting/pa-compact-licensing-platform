import { ModalToggleButton, type ModalRef } from "@trussworks/react-uswds";
import type { TFunction } from "i18next";
import Link from "next/link";
import { RefObject, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import ConfirmModal from "src/components/ConfirmModal";
import DataTable, { type Column } from "src/components/DataTable";
import { formatDate } from "src/lib/dates";
import type { StateStatus } from "src/lib/settings";

/** Returns the text for whether `state` can be a state of qualifying license: yes, no, or not yet with the Commission's note on why. */
function stateOfQualifyingLicenseLabel(
  t: TFunction<"settings">,
  state: StateStatus,
) {
  if (state.can_be_qualifying_license_state) return t("states.yes");
  if (state.can_be_qualifying_license_state_note)
    return t("states.notYet", {
      note: state.can_be_qualifying_license_state_note,
    });
  return t("states.no");
}

/**
 * Returns the columns of the table of member states. A state that is not live but can be a state of
 * qualifying license gets a button that opens the confirmation in `modalRef` and passes the state
 * to `onAskToMakeLive`.
 */
function statesTableColumns(
  t: TFunction<"settings">,
  modalRef: RefObject<ModalRef | null>,
  onAskToMakeLive: (state: StateStatus) => void,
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
        if (!state.can_be_qualifying_license_state) return t("states.notLive");
        return (
          <ModalToggleButton
            modalRef={modalRef}
            opener
            outline
            onClick={() => onAskToMakeLive(state)}
          >
            {t("states.makeLive", { state: state.name })}
          </ModalToggleButton>
        );
      },
    },
    {
      key: "canBeStateOfQualifyingLicense",
      header: t("states.canBeStateOfQualifyingLicense"),
      cell: (state) => stateOfQualifyingLicenseLabel(t, state),
    },
    {
      key: "settings",
      header: t("states.settings"),
      cell: (state) => (
        // The state is a query parameter because the site is built into fixed files, which cannot
        // have a page for each state in the path.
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
  /** Makes a state live, which lets PAs choose it, once the Commission confirms. */
  onMakeLive: (state: StateStatus) => void;
}

/**
 * Every member state and what PAs can do there, with "Make {state} live" behind a
 * confirmation, since going live can't be undone.
 */
export default function StatesTable({ states, onMakeLive }: StatesTableProps) {
  const { t } = useTranslation("settings");
  const modalRef = useRef<ModalRef>(null);
  const [stateToMakeLive, setStateToMakeLive] = useState<StateStatus | null>(
    null,
  );
  const name = stateToMakeLive?.name;
  return (
    <>
      <DataTable
        caption={t("states.caption")}
        rowKey={(state) => state.code}
        rows={states}
        columns={statesTableColumns(t, modalRef, setStateToMakeLive)}
      />
      <ConfirmModal
        id="make-live"
        modalRef={modalRef}
        heading={t("states.confirmHeading", { state: name })}
        confirmLabel={t("states.makeLive", { state: name })}
        onConfirm={() => stateToMakeLive && onMakeLive(stateToMakeLive)}
      >
        {t("states.confirmBody", { state: name })}
      </ConfirmModal>
    </>
  );
}
