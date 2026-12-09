import { useRef } from "react";
import { beforeAll, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ModalToggleButton, type ModalRef } from "@trussworks/react-uswds";

import { expectNoAxeViolations } from "src/tests/axe";
import ConfirmModal from "./ConfirmModal";

// The modal's focus trap counts an element as visible only if it has layout, which jsdom never gives.
beforeAll(() => {
  vi.spyOn(Element.prototype, "getClientRects").mockReturnValue([
    {},
  ] as unknown as DOMRectList);
});

function PageWithConfirmModal({
  onConfirm,
  cancelLabel,
}: {
  onConfirm: () => void;
  cancelLabel?: string;
}) {
  const modalRef = useRef<ModalRef>(null);
  return (
    <>
      <ModalToggleButton modalRef={modalRef} opener>
        Open
      </ModalToggleButton>
      <ConfirmModal
        id="record-decision"
        modalRef={modalRef}
        heading="Record Sample State's decision"
        confirmLabel="Record decision"
        cancelLabel={cancelLabel}
        onConfirm={onConfirm}
      >
        Jordan Sample is eligible to participate in the compact.
      </ConfirmModal>
    </>
  );
}

const isModalOpen = () =>
  document.getElementById("record-decision")?.classList.contains("is-visible");

async function renderAndOpenModal(onConfirm = vi.fn(), cancelLabel?: string) {
  render(
    <PageWithConfirmModal onConfirm={onConfirm} cancelLabel={cancelLabel} />,
  );
  await userEvent.click(screen.getByRole("button", { name: "Open" }));
  return onConfirm;
}

describe("ConfirmModal", () => {
  it("opens as a dialog named by its heading and described by its text", async () => {
    await renderAndOpenModal();

    expect(isModalOpen()).toBe(true);
    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveAccessibleName("Record Sample State's decision");
    expect(dialog).toHaveAccessibleDescription(
      "Jordan Sample is eligible to participate in the compact.",
    );
  });

  it("calls onConfirm once and closes when the confirm button is clicked", async () => {
    const onConfirm = await renderAndOpenModal();

    await userEvent.click(
      screen.getByRole("button", { name: "Record decision" }),
    );

    expect(onConfirm).toHaveBeenCalledOnce();
    expect(isModalOpen()).toBe(false);
  });

  it("closes without calling onConfirm when Go back is clicked", async () => {
    const onConfirm = await renderAndOpenModal();

    await userEvent.click(screen.getByRole("button", { name: "Go back" }));

    expect(onConfirm).not.toHaveBeenCalled();
    expect(isModalOpen()).toBe(false);
  });

  it("labels the go-back button with cancelLabel when given one", async () => {
    await renderAndOpenModal(vi.fn(), "Cancel");

    expect(screen.getByRole("button", { name: "Cancel" })).toBeInTheDocument();
  });

  it("has no axe violations while open", async () => {
    await renderAndOpenModal();

    await expectNoAxeViolations(document.body);
  });
});
