import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";

import { expectNoAxeViolations } from "src/tests/axe";
import StepIndicator from "./StepIndicator";

const STEPS = ["Your license and details", "Statements and submit", "Review"];

const stepListItem = (label: string) =>
  screen.getAllByText(label)[0].closest("li");

describe("StepIndicator", () => {
  it("marks steps before the current one complete, and those after it not", async () => {
    const { container } = render(<StepIndicator steps={STEPS} current={1} />);

    expect(stepListItem(STEPS[0])).toHaveClass(
      "usa-step-indicator__segment--complete",
    );
    expect(stepListItem(STEPS[1])).toHaveClass(
      "usa-step-indicator__segment--current",
    );
    expect(stepListItem(STEPS[2])).not.toHaveClass(
      "usa-step-indicator__segment--complete",
      "usa-step-indicator__segment--current",
    );
    await expectNoAxeViolations(container);
  });

  it("shows the current step in a level 2 heading by default", () => {
    render(<StepIndicator steps={STEPS} current={0} />);

    expect(screen.getByRole("heading", { level: 2 })).toHaveTextContent(
      /Step\s*1\s*of 3\s*Your license and details/,
    );
  });

  it("uses a level 3 heading when headingLevel is h3", () => {
    render(<StepIndicator steps={STEPS} current={0} headingLevel="h3" />);

    expect(screen.getByRole("heading", { level: 3 })).toBeInTheDocument();
  });
});
