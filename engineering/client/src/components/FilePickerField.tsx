import { FileInput, FileInputRef, Label } from "@trussworks/react-uswds";
import { useTranslation } from "react-i18next";

import "src/styles/form.scss";
import { useFormContext } from "react-hook-form";
import {
  ChangeEvent,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";

import {
  MAX_UPLOAD_BYTES,
  UploadError,
  UploadTarget,
  contentTypeFor,
  uploadDocument,
  waitForScan,
} from "src/lib/documents";

/** What the field stores in the form: the uploaded document, once its scan is clean. */
export interface UploadedDocument {
  id: string;
  fileName: string;
}

export interface FilePickerFieldProps {
  id: string;
  label: string;
  /** What the document is, such as `nccpa_certificate`. It is free text, because the Commission has not listed the documents it requires. */
  kind: string;
  /** Where the upload goes: the signed-in PA's own documents by default, or a state's. */
  target?: UploadTarget;
  accept?: string;
  hint?: string;
  optional?: boolean;
  disabled?: boolean;
  /**
   * A document uploaded before the page loaded whose malware scan had not finished. The field
   * waits for the scan as it does for a file just chosen, and stores the document once clean.
   */
  scanningDocument?: UploadedDocument;
  /**
   * Called with whether a file is being uploaded or scanned, since the stored value is empty
   * until the scan finds the file clean. A form uses it to keep the user from continuing
   * before the file is ready.
   */
  onInProgressChange?: (inProgress: boolean) => void;
}

/** Where the chosen file is on its way to being stored and scanned, or why it was not accepted. `name` is the file's name. */
type UploadStatus =
  | { state: "idle" }
  | { state: "uploading" | "scanning" | "uploaded"; name: string }
  | {
      state: "tooLarge" | "wrongType" | "rejected" | "failed";
      name: string;
    };

const OWN_DOCUMENTS: UploadTarget = { kind: "me" };

/**
 * A USWDS file input that uploads the chosen file, waits for its malware scan,
 * and stores `{ id, fileName }` in the form once the scan finds it clean. A
 * file that fails to upload or fails the scan leaves the field empty. When the
 * form starts with a value for the field, that document shows as the chosen file.
 * So does `scanningDocument`, which is stored once its scan finds it clean.
 */
export function FilePickerField({
  id,
  label,
  kind,
  target = OWN_DOCUMENTS,
  accept,
  hint,
  optional = false,
  disabled = false,
  scanningDocument,
  onInProgressChange,
}: FilePickerFieldProps) {
  const { t } = useTranslation("common");
  const form = useFormContext();
  const fileInputRef = useRef<FileInputRef | null>(null);
  const scanInProgress = useRef<AbortController | null>(null);
  const [status, setStatus] = useState<UploadStatus>({ state: "idle" });
  // The same place as `target`, kept as one object until the place changes. A caller may pass a
  // new object on every render, which would otherwise start the wait for a scan again each time.
  const stateCode = target.kind === "state" ? target.stateCode : null;
  const uploadTarget = useMemo<UploadTarget>(
    () => (stateCode ? { kind: "state", stateCode } : OWN_DOCUMENTS),
    [stateCode],
  );

  /**
   * Waits for a document's malware scan and stores the document in the form once the scan finds
   * it clean. `getDocumentId` resolves to the document's ID, uploading the file first when it
   * was just chosen. A failure shows why, unless another file has replaced this one since.
   */
  const storeDocumentOnceClean = useCallback(
    async (name: string, getDocumentId: () => Promise<string>) => {
      scanInProgress.current?.abort();
      const controller = new AbortController();
      scanInProgress.current = controller;
      try {
        const documentId = await getDocumentId();
        setStatus({ state: "scanning", name });
        await waitForScan(uploadTarget, documentId, controller.signal);
        form?.setValue(id, { id: documentId, fileName: name });
        setStatus({ state: "uploaded", name });
      } catch (error) {
        if (controller.signal.aborted) {
          return;
        }
        const reason = error instanceof UploadError ? error.reason : "failed";
        setStatus({ state: reason, name });
      }
    },
    [form, id, uploadTarget],
  );

  useEffect(() => {
    // Show the document the form already holds, or the one still being scanned, as the chosen
    // file. The input cannot be given the real file, so an empty file with the same name
    // stands in for it.
    const alreadyUploaded = form?.getValues(id) as UploadedDocument | undefined;
    const shown = alreadyUploaded?.fileName
      ? alreadyUploaded
      : scanningDocument;
    if (!shown || !fileInputRef.current) {
      return;
    }
    fileInputRef.current.files[0] = new File([], shown.fileName);
    fileInputRef.current.input!.required = false;
    if (shown === scanningDocument) {
      void storeDocumentOnceClean(shown.fileName, async () => shown.id);
    } else {
      setStatus({ state: "uploaded", name: shown.fileName });
    }
  }, [id, form, scanningDocument, storeDocumentOnceClean]);

  // Stop waiting for the scan when the field is removed from the page.
  useEffect(() => () => scanInProgress.current?.abort(), []);

  const inProgress =
    status.state === "uploading" || status.state === "scanning";
  useEffect(() => {
    onInProgressChange?.(inProgress);
  }, [inProgress, onInProgressChange]);

  const uploadChosenFile = async (event: ChangeEvent<HTMLInputElement>) => {
    scanInProgress.current?.abort();
    form?.setValue(id, undefined);
    const file = event.target.files?.[0];
    if (!file) {
      setStatus({ state: "idle" });
      return;
    }
    const { name } = file;
    if (!contentTypeFor(name)) {
      setStatus({ state: "wrongType", name });
      return;
    }
    if (file.size > MAX_UPLOAD_BYTES) {
      setStatus({ state: "tooLarge", name });
      return;
    }
    await storeDocumentOnceClean(name, async () => {
      setStatus({ state: "uploading", name });
      return (await uploadDocument(uploadTarget, file, kind)).id;
    });
  };

  const isError = ["tooLarge", "wrongType", "rejected", "failed"].includes(
    status.state,
  );
  const message =
    status.state === "idle"
      ? null
      : t(`filePicker.${status.state}`, { name: status.name });
  const describedBy = [hint && `${id}Hint`, message && `${id}Status`]
    .filter(Boolean)
    .join(" ");

  return (
    <>
      <Label
        htmlFor={id}
        hint={optional ? t("optionalText") : null}
        requiredMarker={!optional}
      >
        {label}
      </Label>
      {hint && (
        <div className="usa-hint" id={`${id}Hint`}>
          {hint}
        </div>
      )}
      <div
        id={`${id}Status`}
        className={[
          isError ? "usa-error-message" : "usa-hint",
          message && hint && "margin-top-1",
        ]
          .filter(Boolean)
          .join(" ")}
        role={isError ? "alert" : "status"}
      >
        {message}
      </div>
      <FileInput
        id={id}
        name={id}
        accept={accept}
        required={!optional}
        disabled={disabled}
        onChange={uploadChosenFile}
        aria-describedby={describedBy || undefined}
        ref={fileInputRef}
      />
    </>
  );
}

export default FilePickerField;
