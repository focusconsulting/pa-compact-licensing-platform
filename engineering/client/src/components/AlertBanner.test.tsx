import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";

import { expectNoAxeViolations } from "src/tests/axe";
import AlertBanner from "./AlertBanner";

describe("an alert on a page", () => {
  it("shows a success alert with its heading and text, in the status role", async () => {
    const { container } = render(
      <AlertBanner type="success" heading="Decision recorded">
        PA Compact emailed Jordan Sample.
      </AlertBanner>,
    );

    const alert = screen.getByRole("status");
    expect(alert).toHaveClass("usa-alert--success");
    expect(
      screen.getByRole("heading", { level: 2, name: "Decision recorded" }),
    ).toBeInTheDocument();
    expect(screen.getByText("PA Compact emailed Jordan Sample.")).toHaveClass(
      "usa-alert__text",
    );
    await expectNoAxeViolations(container);
  });

  // A screen reader announces the alert role at once, and the status role when it is next idle.
  it.each(["error", "emergency"] as const)(
    "gives an %s alert the alert role",
    (type) => {
      render(<AlertBanner type={type} heading="Something went wrong" />);

      expect(screen.getByRole("alert")).toHaveClass(`usa-alert--${type}`);
    },
  );

  it("uses a level 3 heading when headingLevel is h3", () => {
    render(<AlertBanner type="info" heading="Note" headingLevel="h3" />);

    expect(screen.getByRole("heading", { level: 3 })).toBeInTheDocument();
  });

  it("shows a slim alert with no heading when given no heading", () => {
    render(
      <AlertBanner type="info" slim>
        No license record on file.
      </AlertBanner>,
    );

    expect(screen.getByRole("status")).toHaveClass("usa-alert--slim");
    expect(screen.queryByRole("heading")).toBeNull();
  });
});
