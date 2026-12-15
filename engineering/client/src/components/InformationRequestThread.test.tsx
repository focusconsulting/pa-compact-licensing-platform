import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { expectNoAxeViolations } from "src/tests/axe";
import InformationRequestThread from "./InformationRequestThread";

const TRANSCRIPT = { id: "doc-1", label: "transcript.pdf (PDF, 180 KB)" };

describe("InformationRequestThread", () => {
  it("shows a request with its reply, and opens the file the PA sent when it is chosen", async () => {
    const onOpenFile = vi.fn();
    const { container } = render(
      <InformationRequestThread
        onOpenFile={onOpenFile}
        entries={[
          {
            key: "first",
            askedLine: "You asked on Oct 19, 2026",
            note: "Please send your transcript.",
            repliedLine: "Jordan Sample replied on Oct 21, 2026",
            reply: "My transcript is attached.",
            files: [TRANSCRIPT],
          },
        ]}
      />,
    );

    expect(screen.getByRole("listitem")).toHaveTextContent(
      "You asked on Oct 19, 2026Please send your transcript.Jordan Sample replied on Oct 21, 2026My transcript is attached.transcript.pdf (PDF, 180 KB)",
    );
    await userEvent.click(
      screen.getByRole("button", { name: "transcript.pdf (PDF, 180 KB)" }),
    );
    expect(onOpenFile).toHaveBeenCalledWith(TRANSCRIPT);
    await expectNoAxeViolations(container);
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
