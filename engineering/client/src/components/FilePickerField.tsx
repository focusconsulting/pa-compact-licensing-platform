import { FileInput, FileInputRef, Label } from "@trussworks/react-uswds";
import { useTranslation } from "react-i18next";

import "src/styles/form.scss";
import { useFormContext } from "react-hook-form";
import { ChangeEvent, useEffect, useRef, useState } from "react";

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
}: FilePickerFieldProps) {
  const { t } = useTranslation("common");
  const form = useFormContext();
  const fileInputRef = useRef<FileInputRef | null>(null);
  const scanInProgress = useRef<AbortController | null>(null);
  const [status, setStatus] = useState<UploadStatus>({ state: "idle" });

  useEffect(() => {
    // Show the document the form already holds as the chosen file. The input cannot be given
    // the real file, so an empty file with the same name stands in for it.
    const alreadyUploaded = form?.getValues(id) as UploadedDocument | undefined;
    if (alreadyUploaded?.fileName && fileInputRef.current) {
      fileInputRef.current.files[0] = new File([], alreadyUploaded.fileName);
      fileInputRef.current.input!.required = false;
      setStatus({ state: "uploaded", name: alreadyUploaded.fileName });
    }
  }, [id, form]);

  // Stop waiting for the scan when the field is removed from the page.
  useEffect(() => () => scanInProgress.current?.abort(), []);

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
    const controller = new AbortController();
    scanInProgress.current = controller;
    try {
      setStatus({ state: "uploading", name });
      const document = await uploadDocument(target, file, kind);
      // The user may have chosen another file, or left the page, while this one uploaded.
      controller.signal.throwIfAborted();
      setStatus({ state: "scanning", name });
      await waitForScan(target, document.id, controller.signal);
      form?.setValue(id, { id: document.id, fileName: name });
      setStatus({ state: "uploaded", name });
    } catch (error) {
      if (controller.signal.aborted) {
        return;
      }
      const reason = error instanceof UploadError ? error.reason : "failed";
      setStatus({ state: reason, name });
    }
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
