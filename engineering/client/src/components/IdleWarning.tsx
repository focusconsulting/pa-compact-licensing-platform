import { useEffect, useRef } from "react";
import {
  Button,
  Modal,
  ModalFooter,
  ModalHeading,
  type ModalRef,
} from "@trussworks/react-uswds";
import { useTranslation } from "react-i18next";

export interface IdleWarningProps {
  isOpen: boolean;
  /** Seconds until the person is signed out. */
  secondsLeft: number;
  onStaySignedIn: () => void;
}

/**
 * The dialog that asks a signed-in person who has stopped using the page
 * whether they are still there, with one button to stay signed in. A screen
 * reader reads the time left once, when the dialog opens, not each second.
 */
export default function IdleWarning({
  isOpen,
  secondsLeft,
  onStaySignedIn,
}: IdleWarningProps) {
  const { t } = useTranslation("login");
  const modalRef = useRef<ModalRef>(null);

  useEffect(() => {
    modalRef.current?.toggleModal(undefined, isOpen);
  }, [isOpen]);

  return (
    <Modal
      ref={modalRef}
      id="idle-warning"
      aria-labelledby="idle-warning-heading"
      aria-describedby="idle-warning-description"
      forceAction
    >
      <ModalHeading id="idle-warning-heading">{t("idle.heading")}</ModalHeading>
      <div className="usa-prose">
        <p id="idle-warning-description">
          {t("idle.text", { count: secondsLeft })}
        </p>
      </div>
      <ModalFooter>
        <Button type="button" onClick={onStaySignedIn}>
          {t("idle.staySignedIn")}
        </Button>
      </ModalFooter>
    </Modal>
  );
}
