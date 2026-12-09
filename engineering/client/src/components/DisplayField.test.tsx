import { screen } from "@testing-library/react";
import { describe, it, expect } from "vitest";

import DisplayField from "./DisplayField";
import { renderWithForm } from "../tests/util";
import { expectNoAxeViolations } from "../tests/axe";

describe("DisplayField component", () => {
  it("renders label and value", () => {
    renderWithForm(<DisplayField id="field1" label="Name" value="John Doe" />);
    expect(screen.getByText("Name")).toBeInTheDocument();
    expect(screen.getByText("John Doe")).toBeInTheDocument();
  });

  it("renders hint when provided", () => {
    renderWithForm(
      <DisplayField
        id="field1"
        label="Name"
        value="John"
        hint="Enter your name"
      />,
    );
    const hint = screen.getByText("Enter your name");
    expect(hint).toHaveClass("usa-hint");
  });

  it("does not render hint when not provided", () => {
    renderWithForm(<DisplayField id="field1" label="Name" value="John" />);
    expect(screen.queryByText("Enter your name")).not.toBeInTheDocument();
    expect(screen.getByText("John")).toBeInTheDocument();
  });

  it("shows today's date when asCurrentDateInput is true and the form has none", () => {
    const today = new Date();
    const month = (today.getMonth() + 1).toString().padStart(2, "0");
    const day = today.getDate().toString().padStart(2, "0");
    const year = today.getFullYear();
    const expectedDisplay = `${month}/${day}/${year}`;

    renderWithForm(
      <DisplayField id="dateField" label="Date" asCurrentDateInput />,
    );
    expect(screen.getByText(expectedDisplay)).toBeInTheDocument();
  });

  it("shows a date already in the form as MM/DD/YYYY", () => {
    renderWithForm(
      <DisplayField id="dateField" label="Date" asCurrentDateInput />,
      { defaultValues: { dateField: "2025-03-15" } },
    );
    expect(screen.getByText("03/15/2025")).toBeInTheDocument();
  });

  it("has no axe violations", async () => {
    const { container } = renderWithForm(
      <DisplayField id="shown" label="Licence number" value="PA-123" />,
    );
    await expectNoAxeViolations(container);
  });
});
