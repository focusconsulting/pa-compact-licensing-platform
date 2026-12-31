import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";

import labels from "src/i18n/en/status.json";
import {
  PUBLIC_PILL_BY_STATUS,
  PILL_TONES,
  STATUS_TONES,
  type StatusKind,
  type StatusView,
} from "src/lib/status";
import { expectNoAxeViolations } from "src/tests/axe";
import StatusTag from "./StatusTag";

// Loosely typed, to render every status from a list.
const AnyStatusTag = StatusTag as (props: {
  kind: StatusKind;
  status: string;
  view?: StatusView;
}) => React.JSX.Element;

// Every status of every kind, from `STATUS_TONES`, which must list every status the API documents.
const EVERY_STATUS = (Object.keys(STATUS_TONES) as StatusKind[]).flatMap(
  (kind) =>
    Object.entries(STATUS_TONES[kind]).map(([status, tone]) => ({
      kind,
      status,
      tone,
    })),
);

function renderStatusTag(kind: StatusKind, status: string, view?: StatusView) {
  render(<AnyStatusTag kind={kind} status={status} view={view} />);
}

describe("the tag that shows a status", () => {
  it.each(EVERY_STATUS)(
    "shows staff the $kind status $status in its tone",
    ({ kind, status, tone }) => {
      renderStatusTag(kind, status, "staff");

      const tag = screen.getByText(
        (labels[kind] as Record<string, string>)[status],
      );
      expect(tag).toHaveClass("usa-tag", `status-tag--${tone}`);
    },
  );

  it.each(
    EVERY_STATUS.filter(
      ({ kind }) => kind === "privilege" || kind === "license",
    ),
  )(
    "shows the public Active or Inactive for the $kind status $status",
    ({ kind, status }) => {
      renderStatusTag(kind, status, "public");

      const activeOrInactive = (
        PUBLIC_PILL_BY_STATUS[
          kind as keyof typeof PUBLIC_PILL_BY_STATUS
        ] as Record<string, "active" | "inactive">
      )[status];
      expect(screen.getByText(labels.pill[activeOrInactive])).toHaveClass(
        `status-tag--${PILL_TONES[activeOrInactive]}`,
      );
    },
  );

  it.each(
    EVERY_STATUS.filter(
      ({ kind }) => kind === "application" || kind === "privilegeRequest",
    ),
  )(
    "shows the public the $kind status $status itself",
    ({ kind, status, tone }) => {
      renderStatusTag(kind, status, "public");

      expect(
        screen.getByText((labels[kind] as Record<string, string>)[status]),
      ).toHaveClass(`status-tag--${tone}`);
    },
  );

  it("shows an encumbered license as Inactive when no view is given", () => {
    render(<StatusTag kind="license" status="encumbered" />);

    expect(screen.getByText("Inactive")).toBeInTheDocument();
    expect(screen.queryByText("Encumbered")).toBeNull();
  });

  it("has no accessibility errors", async () => {
    const { container } = render(
      <StatusTag kind="application" status="eligible" />,
    );

    await expectNoAxeViolations(container);
  });
});
