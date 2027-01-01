import type { components } from "src/api/schema";
import { api } from "src/lib/api";

/** A document's details as the API returns them; `scan_status` is `clean` once it may be downloaded. */
export type DocumentDetails = components["schemas"]["DocumentOut"];

/** Where an upload goes: the signed-in PA's own documents, or a state's. */
export type UploadTarget =
  { kind: "me" } | { kind: "state"; stateCode: string };

/** The largest file the API accepts. The client checks it only to tell the user sooner; the API enforces it (constitution Principle II). */
export const MAX_UPLOAD_BYTES = 20 * 1024 * 1024;

/** Each file extension the API accepts, and the content type it declares for it. */
export const CONTENT_TYPE_BY_EXTENSION: Record<string, string> = {
  ".pdf": "application/pdf",
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".csv": "text/csv",
  ".docx":
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
};

const SCAN_POLL_INTERVAL_MS = 2000;

/** An upload that did not finish. `reason` is `rejected` when the malware scan found something, and `failed` for anything else. */
export class UploadError extends Error {
  constructor(readonly reason: "rejected" | "failed") {
    super(reason);
  }
}

/** Returns the content type the API expects for a file name, or undefined when the API does not accept files with its extension. */
export function contentTypeFor(fileName: string): string | undefined {
  const dot = fileName.lastIndexOf(".");
  return dot < 0
    ? undefined
    : CONTENT_TYPE_BY_EXTENSION[fileName.slice(dot).toLowerCase()];
}

/** Asks the API to create a document, in the PA's own documents or a state's. The response includes the form to post the file to storage with. */
async function createDocument(
  target: UploadTarget,
  body: components["schemas"]["DocumentUploadIn"],
) {
  if (target.kind === "me") {
    return api.POST("/api/me/documents", { body });
  }
  return api.POST("/api/states/{state_code}/documents", {
    params: { path: { state_code: target.stateCode } },
    body,
  });
}

/** Asks the API for a document's details, which include its scan status. */
async function fetchDocumentDetails(target: UploadTarget, documentId: string) {
  if (target.kind === "me") {
    return api.GET("/api/me/documents/{document_id}", {
      params: { path: { document_id: documentId } },
    });
  }
  return api.GET("/api/states/{state_code}/documents/{document_id}", {
    params: { path: { state_code: target.stateCode, document_id: documentId } },
  });
}

/**
 * Tells the API that one of the PA's own documents is not wanted while its scan
 * is still `pending`, so that no page waits for the scan. Resolves to whether
 * the API cancelled the upload; it refuses once the scan has finished.
 */
export async function cancelUpload(documentId: string): Promise<boolean> {
  const { response } = await api.POST(
    "/api/me/documents/{document_id}/cancel-upload",
    { params: { path: { document_id: documentId } } },
  );
  return response.ok;
}

/**
 * Uploads a file. Creates the document through the API, then posts the file
 * straight to storage with the form the API returned, so the API never handles
 * the file's contents. `kind` says what the document is. Resolves to the
 * document, whose scan is still `pending`. The form carries its own signature,
 * so the post to storage sends no ID token. When storage does not take the
 * file, the PA's document is cancelled before the upload fails.
 */
export async function uploadDocument(
  target: UploadTarget,
  file: File,
  kind: string,
): Promise<DocumentDetails> {
  const contentType = contentTypeFor(file.name);
  if (!contentType) {
    throw new UploadError("failed");
  }
  const { data } = await createDocument(target, {
    file_name: file.name,
    content_type: contentType as components["schemas"]["DocumentType"],
    size_bytes: file.size,
    kind,
  });
  if (!data) {
    throw new UploadError("failed");
  }
  const form = new FormData();
  Object.entries(data.data.upload.fields).forEach(([name, value]) =>
    form.append(name, value),
  );
  // The file goes last, because storage ignores any field after it.
  form.append("file", file);
  const storageTookTheFile = await globalThis
    .fetch(data.data.upload.url, { method: "POST", body: form })
    .then(
      (storageResponse) => storageResponse.ok,
      () => false,
    );
  if (!storageTookTheFile) {
    // Without this the API would report the document as still being scanned for 15 minutes,
    // and a page that loads it would wait for a file that never arrived. Only a PA's own
    // upload can be cancelled. The upload has failed whether or not the cancelling succeeds.
    if (target.kind === "me") {
      await cancelUpload(data.data.document.id).catch(() => false);
    }
    throw new UploadError("failed");
  }
  return data.data.document;
}

/**
 * Asks the API for the document every `pollIntervalMs` until its malware scan
 * finishes. Resolves to the clean document. Rejects with an `UploadError`
 * whose reason is `rejected` when malware was found and `failed` when the
 * file could not be checked. Stops when `signal` aborts.
 */
export async function waitForScan(
  target: UploadTarget,
  documentId: string,
  signal: AbortSignal,
  pollIntervalMs = SCAN_POLL_INTERVAL_MS,
): Promise<DocumentDetails> {
  const { data } = await fetchDocumentDetails(target, documentId);
  if (!data) {
    throw new UploadError("failed");
  }
  const scanStatus = data.data.scan_status;
  if (scanStatus === "clean") {
    return data.data;
  }
  if (scanStatus === "infected") {
    throw new UploadError("rejected");
  }
  if (scanStatus === "error") {
    throw new UploadError("failed");
  }
  signal.throwIfAborted();
  await new Promise<void>((resolve, reject) => {
    const timer = setTimeout(resolve, pollIntervalMs);
    signal.addEventListener(
      "abort",
      () => {
        clearTimeout(timer);
        reject(signal.reason);
      },
      { once: true },
    );
  });
  return waitForScan(target, documentId, signal, pollIntervalMs);
}
