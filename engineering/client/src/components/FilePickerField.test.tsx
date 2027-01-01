import { describe, it, expect, vi, beforeEach } from "vitest";
import { fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { CognitoUserSession } from "amazon-cognito-identity-js";

import * as authLib from "src/lib/auth";
import { MAX_UPLOAD_BYTES } from "src/lib/documents";
import { routeFetch } from "src/tests/fetch";
import { FilePickerField } from "./FilePickerField";
import { renderWithForm } from "../tests/util";
import { expectNoAxeViolations } from "../tests/axe";

vi.mock("src/lib/auth");

const DOCUMENT_ID = "0b9c7a52-4f1e-4d38-9f43-2a5d6f1c8e70";
const PENDING_DOCUMENT = {
  id: DOCUMENT_ID,
  file_name: "proof.pdf",
  content_type: "application/pdf",
  size_bytes: 1,
  kind: "proof",
  scan_status: "pending",
  created_at: "2026-11-05T15:04:05Z",
};

/**
 * Answers the three requests of an upload: creating the document, posting the file to storage,
 * and reading the document, whose scan status is each of `scanStatus` in turn.
 */
function routeUploadWithScanStatus(scanStatus: string | string[]) {
  const statuses = Array.isArray(scanStatus) ? scanStatus : [scanStatus];
  return routeFetch({
    "POST /api/me/documents": Response.json(
      {
        data: {
          document: PENDING_DOCUMENT,
          upload: {
            url: "http://storage.test/documents",
            fields: { key: `documents/${DOCUMENT_ID}` },
            expires_at: "2026-11-05T15:09:05Z",
          },
        },
      },
      { status: 201 },
    ),
    "POST /documents": new Response(null, { status: 204 }),
    [`GET /api/me/documents/${DOCUMENT_ID}`]: statuses.map((scan_status) =>
      Response.json({ data: { ...PENDING_DOCUMENT, scan_status } }),
    ),
  });
}

const CANCEL_UPLOAD_ROUTE = `POST /api/me/documents/${DOCUMENT_ID}/cancel-upload`;
/** Answers every read of the document with its scan still `pending`. */
const SCAN_STILL_RUNNING = {
  [`GET /api/me/documents/${DOCUMENT_ID}`]: Response.json({
    data: PENDING_DOCUMENT,
  }),
};

function fileInput() {
  return document.querySelector<HTMLInputElement>('input[type="file"]')!;
}

beforeEach(() => {
  vi.mocked(authLib.getCurrentSession).mockResolvedValue({
    getIdToken: () => ({ getJwtToken: () => "token" }),
  } as CognitoUserSession);
});

describe("FilePickerField component", () => {
  it("renders the label", () => {
    renderWithForm(
      <FilePickerField id="doc" label="Upload document" kind="proof" />,
    );
    expect(screen.getByText("Upload document")).toBeInTheDocument();
  });

  it("renders hint text when provided", () => {
    renderWithForm(
      <FilePickerField
        id="doc"
        label="Upload document"
        kind="proof"
        hint="PDF only"
      />,
    );
    expect(screen.getByText("PDF only")).toBeInTheDocument();
    expect(fileInput()).toHaveAttribute("aria-describedby", "docHint");
  });

  it("shows optional text when optional prop is set", () => {
    renderWithForm(
      <FilePickerField
        id="doc"
        label="Upload document"
        kind="proof"
        optional
      />,
    );
    expect(screen.getByText(/Optional/i)).toBeInTheDocument();
  });

  it("renders with accept attribute when provided", () => {
    renderWithForm(
      <FilePickerField
        id="doc"
        label="Upload document"
        kind="proof"
        accept=".pdf"
      />,
    );
    expect(fileInput()).toHaveAttribute("accept", ".pdf");
  });

  it("stores the document's id and file name in the form once its scan is clean", async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn();
    routeUploadWithScanStatus("clean");
    renderWithForm(
      <FilePickerField
        id="doc"
        label="Upload document"
        kind="proof"
        optional
      />,
      { onSubmit },
    );

    await user.upload(fileInput(), new File(["%"], "proof.pdf"));
    expect(await screen.findByText("proof.pdf uploaded.")).toHaveAttribute(
      "role",
      "status",
    );
    await user.click(screen.getByRole("button", { name: "Submit" }));

    expect(onSubmit.mock.calls[0][0].doc).toEqual({
      id: DOCUMENT_ID,
      fileName: "proof.pdf",
    });
  });

  it("puts the status on its own line below the hint", async () => {
    const user = userEvent.setup();
    routeUploadWithScanStatus("clean");
    renderWithForm(
      <FilePickerField
        id="doc"
        label="Upload document"
        kind="proof"
        hint="PDF only"
      />,
    );

    await user.upload(fileInput(), new File(["%"], "proof.pdf"));

    expect(await screen.findByText("proof.pdf uploaded.")).toHaveClass(
      "margin-top-1",
    );
    expect(fileInput()).toHaveAttribute(
      "aria-describedby",
      "docHint docStatus",
    );
  });

  it("says it is checking the file while the scan runs", async () => {
    const user = userEvent.setup();
    routeUploadWithScanStatus("pending");
    renderWithForm(
      <FilePickerField id="doc" label="Upload document" kind="proof" />,
    );

    await user.upload(fileInput(), new File(["%"], "proof.pdf"));

    expect(
      await screen.findByText("Checking proof.pdf for viruses…"),
    ).toBeInTheDocument();
  });

  it.each([
    [
      "infected",
      "proof.pdf was rejected because it may contain a virus. Choose another file.",
    ],
    [
      "error",
      "proof.pdf could not be uploaded. Try again, or choose another file.",
    ],
  ])(
    "shows an error and leaves the field empty when the scan is %s",
    async (status, message) => {
      const user = userEvent.setup();
      const onSubmit = vi.fn();
      routeUploadWithScanStatus(status);
      renderWithForm(
        <FilePickerField
          id="doc"
          label="Upload document"
          kind="proof"
          optional
        />,
        { onSubmit },
      );

      await user.upload(fileInput(), new File(["%"], "proof.pdf"));
      expect(await screen.findByRole("alert")).toHaveTextContent(message);
      await user.click(screen.getByRole("button", { name: "Submit" }));

      expect(onSubmit.mock.calls[0][0].doc).toBeUndefined();
      expect(fileInput().getAttribute("aria-describedby")).toBe("docStatus");
    },
  );

  it("refuses a file of a type the API does not accept, without uploading it", async () => {
    const user = userEvent.setup();
    renderWithForm(
      <FilePickerField id="doc" label="Upload document" kind="proof" />,
    );

    await user.upload(fileInput(), new File(["MZ"], "tool.exe"));

    expect(screen.getByRole("alert")).toHaveTextContent(
      "tool.exe is not a PDF, PNG, JPEG, CSV, or Word (.docx) file.",
    );
    expect(globalThis.fetch).not.toHaveBeenCalled();
  });

  it("refuses a file over 20 MB, without uploading it", async () => {
    const user = userEvent.setup();
    renderWithForm(
      <FilePickerField id="doc" label="Upload document" kind="proof" />,
    );
    const oversizedFile = new File(["%"], "scan.pdf");
    Object.defineProperty(oversizedFile, "size", {
      value: MAX_UPLOAD_BYTES + 1,
    });

    await user.upload(fileInput(), oversizedFile);

    expect(screen.getByRole("alert")).toHaveTextContent(
      "scan.pdf is larger than 20 MB.",
    );
    expect(globalThis.fetch).not.toHaveBeenCalled();
  });

  it("clears the error message when the chosen file is cleared", async () => {
    const user = userEvent.setup();
    renderWithForm(
      <FilePickerField id="doc" label="Upload document" kind="proof" />,
    );
    await user.upload(fileInput(), new File(["MZ"], "tool.exe"));

    fireEvent.change(fileInput(), { target: { files: [] } });

    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("shows the second file's error when it is chosen while the first is still being scanned", async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn();
    routeUploadWithScanStatus(["pending", "pending", "clean"]);
    renderWithForm(
      <FilePickerField
        id="doc"
        label="Upload document"
        kind="proof"
        optional
      />,
      { onSubmit },
    );
    await user.upload(fileInput(), new File(["%"], "first.pdf"));
    await screen.findByText("Checking first.pdf for viruses…");

    await user.upload(fileInput(), new File(["%"], "tool.exe"));

    expect(screen.getByRole("alert")).toHaveTextContent(
      "tool.exe is not a PDF",
    );
  });

  it("sends no more requests after it unmounts while a scan is running", async () => {
    const user = userEvent.setup();
    const fetchSpy = routeUploadWithScanStatus("pending");
    const { unmount } = renderWithForm(
      <FilePickerField id="doc" label="Upload document" kind="proof" />,
    );
    await user.upload(fileInput(), new File(["%"], "proof.pdf"));
    await screen.findByText("Checking proof.pdf for viruses…");
    const callsBeforeUnmount = fetchSpy.mock.calls.length;

    unmount();

    expect(fetchSpy.mock.calls.length).toBe(callsBeforeUnmount);
  });

  it("sends a state's upload to that state's endpoint, and says it failed when the API answers 403", async () => {
    const user = userEvent.setup();
    const fetchSpy = routeFetch({
      "POST /api/states/KS/documents": Response.json(
        { code: "FORBIDDEN", details: [] },
        { status: 403 },
      ),
    });
    renderWithForm(
      <FilePickerField
        id="doc"
        label="Upload document"
        kind="order"
        target={{ kind: "state", stateCode: "KS" }}
      />,
    );

    await user.upload(fileInput(), new File(["%"], "order.pdf"));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "order.pdf could not be uploaded.",
    );
    const [request] = fetchSpy.mock.calls[0] as [Request];
    expect(new URL(request.url).pathname).toBe("/api/states/KS/documents");
    expect(fetchSpy).toHaveBeenCalledOnce();
  });

  it("says the upload failed when the API cannot be reached", async () => {
    const user = userEvent.setup();
    routeFetch({});
    renderWithForm(
      <FilePickerField id="doc" label="Upload document" kind="proof" />,
    );

    await user.upload(fileInput(), new File(["%"], "proof.pdf"));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "proof.pdf could not be uploaded.",
    );
  });

  it("shows a document from the form defaults as the chosen file", async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn();
    const earlierDocument = { id: DOCUMENT_ID, fileName: "earlier.pdf" };
    renderWithForm(
      <FilePickerField id="doc" label="Upload document" kind="proof" />,
      {
        defaultValues: { doc: earlierDocument },
        onSubmit,
      },
    );

    expect(fileInput()).not.toBeRequired();
    expect(screen.getByText("earlier.pdf uploaded.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Submit" }));
    expect(onSubmit.mock.calls[0][0].doc).toEqual(earlierDocument);
  });

  it("keeps a document from the form defaults when the field is one of a list", async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn();
    const firstProof = { id: DOCUMENT_ID, fileName: "first.pdf" };
    renderWithForm(
      <FilePickerField
        id="proofs.0.file"
        label="Upload document"
        kind="proof"
      />,
      { defaultValues: { proofs: [{ file: firstProof }] }, onSubmit },
    );

    await user.click(screen.getByRole("button", { name: "Submit" }));
    expect(onSubmit.mock.calls[0][0].proofs).toEqual([{ file: firstProof }]);
  });

  it("stores a document that was still being scanned once its scan is clean", async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn();
    const earlierDocument = { id: DOCUMENT_ID, fileName: "earlier.pdf" };
    routeUploadWithScanStatus("clean");
    renderWithForm(
      <FilePickerField
        id="doc"
        label="Upload document"
        kind="proof"
        scanningDocument={earlierDocument}
      />,
      { onSubmit },
    );

    expect(
      await screen.findByText("earlier.pdf uploaded."),
    ).toBeInTheDocument();
    expect(fileInput()).not.toBeRequired();
    await user.click(screen.getByRole("button", { name: "Submit" }));
    expect(onSubmit.mock.calls[0][0].doc).toEqual(earlierDocument);
  });

  it("shows an error and leaves the field empty when the scan rejects a document that was still being scanned", async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn();
    routeUploadWithScanStatus("infected");
    renderWithForm(
      <FilePickerField
        id="doc"
        label="Upload document"
        kind="proof"
        optional
        scanningDocument={{ id: DOCUMENT_ID, fileName: "earlier.pdf" }}
      />,
      { onSubmit },
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "earlier.pdf was rejected because it may contain a virus. Choose another file.",
    );
    await user.click(screen.getByRole("button", { name: "Submit" }));
    expect(onSubmit.mock.calls[0][0].doc).toBeUndefined();
  });

  it("reports that a file is in progress while its scan runs, and that none is once the scan is clean", async () => {
    const onInProgressChange = vi.fn();
    let answerThatTheScanIsClean!: () => void;
    routeFetch({
      [`GET /api/me/documents/${DOCUMENT_ID}`]: () =>
        new Promise<Response>((resolve) => {
          answerThatTheScanIsClean = () =>
            resolve(
              Response.json({
                data: { ...PENDING_DOCUMENT, scan_status: "clean" },
              }),
            );
        }),
    });
    renderWithForm(
      <FilePickerField
        id="doc"
        label="Upload document"
        kind="proof"
        scanningDocument={{ id: DOCUMENT_ID, fileName: "earlier.pdf" }}
        onInProgressChange={onInProgressChange}
      />,
    );
    await screen.findByText("Checking earlier.pdf for viruses…");
    expect(onInProgressChange).toHaveBeenLastCalledWith(true);

    answerThatTheScanIsClean();

    await screen.findByText("earlier.pdf uploaded.");
    expect(onInProgressChange).toHaveBeenLastCalledWith(false);
  });

  it("empties the field and cancels the upload when the PA removes a file that is being scanned", async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn();
    const onInProgressChange = vi.fn();
    const fetchSpy = routeFetch({
      ...SCAN_STILL_RUNNING,
      [CANCEL_UPLOAD_ROUTE]: Response.json({
        data: { ...PENDING_DOCUMENT, scan_status: "error" },
      }),
    });
    renderWithForm(
      <FilePickerField
        id="doc"
        label="Upload document"
        kind="proof"
        optional
        scanningDocument={{ id: DOCUMENT_ID, fileName: "earlier.pdf" }}
        onInProgressChange={onInProgressChange}
      />,
      { onSubmit },
    );

    await user.click(
      await screen.findByRole("button", { name: "Remove earlier.pdf" }),
    );

    await waitFor(() =>
      expect(screen.queryByText(/earlier\.pdf/)).not.toBeInTheDocument(),
    );
    expect(onInProgressChange).toHaveBeenLastCalledWith(false);
    const requests = fetchSpy.mock.calls.map(([request]) => {
      const { method, url } = request as Request;
      return `${method} ${new URL(url).pathname}`;
    });
    expect(requests.filter((route) => route === CANCEL_UPLOAD_ROUTE)).toEqual([
      CANCEL_UPLOAD_ROUTE,
    ]);
    await user.click(screen.getByRole("button", { name: "Submit" }));
    expect(onSubmit.mock.calls[0][0].doc).toBeUndefined();
  });

  it("shows the file as uploaded when the PA removes it but its scan had already found it clean", async () => {
    const user = userEvent.setup();
    // The scan is `pending` until the PA asks to cancel, and `clean` from then on.
    let scanStatus = "pending";
    routeFetch({
      [`GET /api/me/documents/${DOCUMENT_ID}`]: () =>
        Response.json({
          data: { ...PENDING_DOCUMENT, scan_status: scanStatus },
        }),
      [CANCEL_UPLOAD_ROUTE]: () => {
        scanStatus = "clean";
        return Response.json(
          { code: "INVALID_TRANSITION", details: [] },
          { status: 409 },
        );
      },
    });
    renderWithForm(
      <FilePickerField
        id="doc"
        label="Upload document"
        kind="proof"
        scanningDocument={{ id: DOCUMENT_ID, fileName: "earlier.pdf" }}
      />,
    );

    await user.click(
      await screen.findByRole("button", { name: "Remove earlier.pdf" }),
    );

    expect(
      await screen.findByText("earlier.pdf uploaded."),
    ).toBeInTheDocument();
  });

  // No answer is routed for the request that cancels, so it rejects as it does when the API cannot be reached.
  it("keeps checking the file when the PA removes it and the API cannot be reached", async () => {
    const user = userEvent.setup();
    routeFetch(SCAN_STILL_RUNNING);
    renderWithForm(
      <FilePickerField
        id="doc"
        label="Upload document"
        kind="proof"
        scanningDocument={{ id: DOCUMENT_ID, fileName: "earlier.pdf" }}
      />,
    );

    await user.click(
      await screen.findByRole("button", { name: "Remove earlier.pdf" }),
    );

    await waitFor(() =>
      expect(globalThis.fetch).toHaveBeenLastCalledWith(
        expect.objectContaining({ method: "GET" }),
      ),
    );
    expect(
      screen.getByText("Checking earlier.pdf for viruses…"),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Remove earlier.pdf" }),
    ).toBeInTheDocument();
  });

  it("offers no button to remove a state's file while it is being scanned", async () => {
    routeFetch({
      [`GET /api/states/KS/documents/${DOCUMENT_ID}`]: Response.json({
        data: PENDING_DOCUMENT,
      }),
    });
    renderWithForm(
      <FilePickerField
        id="doc"
        label="Upload document"
        kind="order"
        target={{ kind: "state", stateCode: "KS" }}
        scanningDocument={{ id: DOCUMENT_ID, fileName: "order.pdf" }}
      />,
    );

    await screen.findByText("Checking order.pdf for viruses…");

    expect(
      screen.queryByRole("button", { name: "Remove order.pdf" }),
    ).not.toBeInTheDocument();
  });

  it("offers no button to remove a file once its scan is clean", async () => {
    routeUploadWithScanStatus("clean");
    renderWithForm(
      <FilePickerField
        id="doc"
        label="Upload document"
        kind="proof"
        scanningDocument={{ id: DOCUMENT_ID, fileName: "earlier.pdf" }}
      />,
    );

    await screen.findByText("earlier.pdf uploaded.");

    expect(
      screen.queryByRole("button", { name: "Remove earlier.pdf" }),
    ).not.toBeInTheDocument();
  });

  it("has no axe violations", async () => {
    const { container } = renderWithForm(
      <FilePickerField
        id="doc"
        label="Upload a document"
        kind="proof"
        hint="PDF only"
      />,
    );
    await expectNoAxeViolations(container);
  });
});
