import { describe, it, expect, vi, beforeEach } from "vitest";

import { routeFetch } from "src/tests/fetch";
import { answerCurrentSessionAsSignedIn } from "src/tests/signIn";
import {
  UploadError,
  cancelUpload,
  contentTypeFor,
  uploadDocument,
  waitForScan,
} from "./documents";

vi.mock("src/lib/auth");

/** A PDF the PA uploaded as proof, whose virus scan has not finished. */
const PENDING_DOCUMENT = {
  id: "0b9c7a52-4f1e-4d38-9f43-2a5d6f1c8e70",
  file_name: "proof.pdf",
  content_type: "application/pdf",
  size_bytes: 3,
  kind: "proof",
  scan_status: "pending",
  created_at: "2026-11-05T15:04:05Z",
};

/** The API's answer to creating a document: the document, and the form to post the file to storage with. */
function documentCreatedResponse() {
  return Response.json(
    {
      data: {
        document: PENDING_DOCUMENT,
        upload: {
          url: "http://storage.test/documents",
          fields: {
            key: `documents/${PENDING_DOCUMENT.id}`,
            "Content-Type": "application/pdf",
          },
          expires_at: "2026-11-05T15:09:05Z",
        },
      },
    },
    { status: 201 },
  );
}

/** The API's answer to reading the document, with its virus scan at `scan_status`. */
function documentResponseWithScanStatus(scan_status: string) {
  return Response.json({ data: { ...PENDING_DOCUMENT, scan_status } });
}

beforeEach(answerCurrentSessionAsSignedIn);

describe("the content type of a file, from its name", () => {
  it.each([
    ["Scan.JPEG", "image/jpeg"],
    ["roster.csv", "text/csv"],
  ])("gives %s the content type %s", (fileName, contentType) => {
    expect(contentTypeFor(fileName)).toBe(contentType);
  });

  it.each(["tool.exe", "README"])(
    "gives %s no content type, because its extension is not accepted",
    (fileName) => {
      expect(contentTypeFor(fileName)).toBeUndefined();
    },
  );
});

describe("uploading a document", () => {
  it("creates the document, then posts the form's fields and the file to storage", async () => {
    const fetchSpy = routeFetch({
      "POST /api/me/documents": documentCreatedResponse(),
      "POST /documents": new Response(null, { status: 204 }),
    });
    const file = new File(["%PD"], "proof.pdf");

    const document = await uploadDocument({ kind: "me" }, file, "proof");

    expect(document.id).toBe(PENDING_DOCUMENT.id);
    const [create] = fetchSpy.mock.calls[0] as [Request];
    expect(await create.json()).toEqual({
      file_name: "proof.pdf",
      content_type: "application/pdf",
      size_bytes: 3,
      kind: "proof",
    });
    const [url, init] = fetchSpy.mock.calls[1] as [string, RequestInit];
    expect(url).toBe("http://storage.test/documents");
    const form = init.body as FormData;
    expect([...form.keys()]).toEqual(["key", "Content-Type", "file"]);
    expect(new Headers(init.headers).has("Authorization")).toBe(false);
  });

  // `routeFetch` rejects any other path, so the upload resolving shows the state's endpoint was called.
  it("creates a state's document through that state's endpoint", async () => {
    routeFetch({
      "POST /api/states/KS/documents": documentCreatedResponse(),
      "POST /documents": new Response(null, { status: 204 }),
    });

    const document = await uploadDocument(
      { kind: "state", stateCode: "KS" },
      new File(["%PD"], "proof.pdf"),
      "order",
    );

    expect(document.scan_status).toBe("pending");
  });

  it.each([
    ["the type is not accepted", "tool.exe", {}],
    [
      "the API refuses it",
      "proof.pdf",
      {
        "POST /api/me/documents": Response.json(
          { code: "VALIDATION_ERROR", details: [] },
          { status: 422 },
        ),
      },
    ],
    [
      "storage refuses it",
      "proof.pdf",
      {
        "POST /api/me/documents": documentCreatedResponse(),
        "POST /documents": new Response("EntityTooLarge", { status: 400 }),
      },
    ],
  ])('throws UploadError("failed") when %s', async (_, name, routes) => {
    routeFetch(routes);

    await expect(
      uploadDocument({ kind: "me" }, new File(["%PD"], name), "proof"),
    ).rejects.toEqual(new UploadError("failed"));
  });
});

describe("uploading a document that storage does not take", () => {
  const CANCEL_UPLOAD_ROUTE = `POST /api/me/documents/${PENDING_DOCUMENT.id}/cancel-upload`;

  /** The method and path of each request `fetchSpy` saw, in order. */
  function getRoutesRequested(fetchSpy: ReturnType<typeof routeFetch>) {
    return fetchSpy.mock.calls.map(([input, init]) => {
      const request =
        input instanceof Request ? input : new Request(input, init);
      return `${request.method} ${new URL(request.url).pathname}`;
    });
  }

  it.each([
    [
      "storage refuses the file",
      () => new Response("EntityTooLarge", { status: 400 }),
    ],
    [
      "storage cannot be reached",
      () => Promise.reject(new TypeError("Failed to fetch")),
    ],
  ])(
    'cancels the PA\'s upload, then throws UploadError("failed"), when %s',
    async (_, storageAnswer) => {
      const fetchSpy = routeFetch({
        "POST /api/me/documents": documentCreatedResponse(),
        "POST /documents": storageAnswer,
        [CANCEL_UPLOAD_ROUTE]: documentResponseWithScanStatus("error"),
      });

      await expect(
        uploadDocument({ kind: "me" }, new File(["%PD"], "proof.pdf"), "proof"),
      ).rejects.toEqual(new UploadError("failed"));
      expect(getRoutesRequested(fetchSpy)).toEqual([
        "POST /api/me/documents",
        "POST /documents",
        CANCEL_UPLOAD_ROUTE,
      ]);
    },
  );

  // No answer is routed for the request that cancels, so it rejects as it does when the API cannot be reached.
  it('throws UploadError("failed") when storage refuses the file and the upload cannot be cancelled', async () => {
    routeFetch({
      "POST /api/me/documents": documentCreatedResponse(),
      "POST /documents": new Response("EntityTooLarge", { status: 400 }),
    });

    await expect(
      uploadDocument({ kind: "me" }, new File(["%PD"], "proof.pdf"), "proof"),
    ).rejects.toEqual(new UploadError("failed"));
  });

  it("cancels nothing when storage refuses a state's file", async () => {
    const fetchSpy = routeFetch({
      "POST /api/states/KS/documents": documentCreatedResponse(),
      "POST /documents": new Response("EntityTooLarge", { status: 400 }),
    });

    await expect(
      uploadDocument(
        { kind: "state", stateCode: "KS" },
        new File(["%PD"], "order.pdf"),
        "order",
      ),
    ).rejects.toEqual(new UploadError("failed"));
    expect(getRoutesRequested(fetchSpy)).toEqual([
      "POST /api/states/KS/documents",
      "POST /documents",
    ]);
  });
});

describe("cancelling an upload", () => {
  it.each([
    ["true when the API cancels the upload", 200, true],
    [
      "false when the API answers 409 because the scan has finished",
      409,
      false,
    ],
  ])("resolves to %s", async (_, status, cancelled) => {
    routeFetch({
      [`POST /api/me/documents/${PENDING_DOCUMENT.id}/cancel-upload`]:
        Response.json(
          status === 200
            ? { data: { ...PENDING_DOCUMENT, scan_status: "error" } }
            : { code: "INVALID_TRANSITION", details: [] },
          { status },
        ),
    });

    expect(await cancelUpload(PENDING_DOCUMENT.id)).toBe(cancelled);
  });
});

describe("waiting for a document's virus scan", () => {
  it("reads the document again until its scan is clean, then returns it", async () => {
    const fetchSpy = routeFetch({
      [`GET /api/me/documents/${PENDING_DOCUMENT.id}`]: [
        documentResponseWithScanStatus("pending"),
        documentResponseWithScanStatus("clean"),
      ],
    });
    const pollIntervalMs = 1;

    const document = await waitForScan(
      { kind: "me" },
      PENDING_DOCUMENT.id,
      new AbortController().signal,
      pollIntervalMs,
    );

    expect(document.scan_status).toBe("clean");
    expect(fetchSpy).toHaveBeenCalledTimes(2);
  });

  // `routeFetch` rejects any other path, so resolving shows the state's endpoint was called.
  it("reads a state's document from that state's endpoint", async () => {
    routeFetch({
      [`GET /api/states/KS/documents/${PENDING_DOCUMENT.id}`]:
        documentResponseWithScanStatus("clean"),
    });

    const document = await waitForScan(
      { kind: "state", stateCode: "KS" },
      PENDING_DOCUMENT.id,
      new AbortController().signal,
    );

    expect(document.id).toBe(PENDING_DOCUMENT.id);
  });

  it.each([
    ["infected", "rejected"],
    ["error", "failed"],
  ])("rejects a document whose scan is %s as %s", async (status, reason) => {
    routeFetch({
      [`GET /api/me/documents/${PENDING_DOCUMENT.id}`]:
        documentResponseWithScanStatus(status),
    });

    await expect(
      waitForScan(
        { kind: "me" },
        PENDING_DOCUMENT.id,
        new AbortController().signal,
      ),
    ).rejects.toEqual(new UploadError(reason as "rejected" | "failed"));
  });

  it('throws UploadError("failed") when the API answers 404', async () => {
    routeFetch({
      [`GET /api/me/documents/${PENDING_DOCUMENT.id}`]: Response.json(
        { code: "NOT_FOUND", details: [] },
        { status: 404 },
      ),
    });

    await expect(
      waitForScan(
        { kind: "me" },
        PENDING_DOCUMENT.id,
        new AbortController().signal,
      ),
    ).rejects.toEqual(new UploadError("failed"));
  });

  it("rejects with the abort reason when aborted between two reads", async () => {
    routeFetch({
      [`GET /api/me/documents/${PENDING_DOCUMENT.id}`]:
        documentResponseWithScanStatus("pending"),
    });
    const controller = new AbortController();
    const pollIntervalLongerThanTheTestMs = 60_000;

    const waiting = waitForScan(
      { kind: "me" },
      PENDING_DOCUMENT.id,
      controller.signal,
      pollIntervalLongerThanTheTestMs,
    );
    await vi.waitFor(() => expect(globalThis.fetch).toHaveBeenCalled());
    controller.abort(new Error("gone"));

    await expect(waiting).rejects.toThrow("gone");
  });
});
