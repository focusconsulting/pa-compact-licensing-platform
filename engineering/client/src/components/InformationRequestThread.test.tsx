import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { expectNoAxeViolations } from "src/tests/axe";
import InformationRequestThread from "./InformationRequestThread";

const TRANSCRIPT = { id: "doc-1", label: "transcript.pdf (PDF, 180 KB)" };

const ANSWERED_REQUEST = {
  key: "first",
  askedLine: "You asked on Oct 19, 2026",
  note: "Please send your transcript.",
  repliedLine: "Jordan Sample replied on Oct 21, 2026",
  reply: "My transcript is attached.",
  files: [TRANSCRIPT],
};

describe("a state's requests for information and the PA's replies", () => {
  it("shows a request with the PA's reply and the file they sent", async () => {
    const { container } = render(
      <InformationRequestThread
        onOpenFile={vi.fn()}
        entries={[ANSWERED_REQUEST]}
      />,
    );

    expect(screen.getByRole("listitem")).toHaveTextContent(
      "You asked on Oct 19, 2026Please send your transcript.Jordan Sample replied on Oct 21, 2026My transcript is attached.transcript.pdf (PDF, 180 KB)",
    );
    await expectNoAxeViolations(container);
  });

  it("calls onOpenFile with the file the PA sent when the file is chosen", async () => {
    const onOpenFile = vi.fn();
    render(
      <InformationRequestThread
        onOpenFile={onOpenFile}
        entries={[ANSWERED_REQUEST]}
      />,
    );

    await userEvent.click(
      screen.getByRole("button", { name: "transcript.pdf (PDF, 180 KB)" }),
    );

    expect(onOpenFile).toHaveBeenCalledWith(TRANSCRIPT);
  });

  it("shows a request the PA has not answered with no reply and no files", () => {
    render(
      <InformationRequestThread
        onOpenFile={vi.fn()}
        entries={[
          {
            key: "first",
            askedLine: "You asked on Oct 19, 2026",
            note: "Please send your transcript.",
            repliedLine: "Jordan Sample has not replied yet.",
            files: [],
          },
        ]}
      />,
    );

    expect(screen.getByRole("listitem")).toHaveTextContent(
      "You asked on Oct 19, 2026Please send your transcript.Jordan Sample has not replied yet.",
    );
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});
