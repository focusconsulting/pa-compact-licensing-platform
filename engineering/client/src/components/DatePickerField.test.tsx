import { describe, it, expect, vi } from "vitest";
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import DatePickerField from "./DatePickerField";
import { renderWithForm } from "../tests/util";
import { expectNoAxeViolations } from "../tests/axe";

/** The text input a person types the date in, which carries the field's `id`. */
function dateTextInput(id: string) {
  return document.getElementById(id) as HTMLInputElement;
}

describe("DatePickerField component", () => {
  it("renders the label", () => {
    renderWithForm(<DatePickerField id="dob" label="Date of birth" />);
    expect(screen.getByText("Date of birth")).toBeInTheDocument();
  });

  it("renders hint text when provided", () => {
    renderWithForm(
      <DatePickerField id="dob" label="Date of birth" hint="MM/DD/YYYY" />,
    );
    expect(screen.getByText("MM/DD/YYYY")).toBeInTheDocument();
  });

  it("does not render hint when not provided", () => {
    renderWithForm(<DatePickerField id="dob" label="Date of birth" />);
    expect(screen.queryByText("MM/DD/YYYY")).not.toBeInTheDocument();
  });

  it("shows optional text when optional prop is set", () => {
    renderWithForm(<DatePickerField id="dob" label="Date of birth" optional />);
    expect(screen.getByText(/Optional/i)).toBeInTheDocument();
  });

  it("shows a date already in the form as MM/DD/YYYY", () => {
    renderWithForm(<DatePickerField id="dob" label="Date of birth" />, {
      defaultValues: { dob: "2000-01-15" },
    });

    expect(dateTextInput("dob")).toHaveValue("01/15/2000");
  });

  // The field sets its value to null when it is removed from a form.
  it("unmounts without throwing", () => {
    const { unmount } = renderWithForm(
      <DatePickerField id="dob" label="Date of birth" />,
    );
    expect(() => unmount()).not.toThrow();
  });

  it("stores a typed date as YYYY-MM-DD", async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn();
    renderWithForm(<DatePickerField id="dob" label="Date of birth" />, {
      onSubmit,
    });

    await user.type(dateTextInput("dob"), "01/15/2000");
    await user.click(screen.getByRole("button", { name: "Submit" }));

    expect(onSubmit.mock.calls[0][0].dob).toBe("2000-01-15");
  });

  it("stores null when a typed date is cleared", async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn();
    renderWithForm(
      <DatePickerField id="dob" label="Date of birth" optional />,
      { onSubmit },
    );
    const input = dateTextInput("dob");

    await user.type(input, "01/15/2000");
    await user.clear(input);
    await user.click(screen.getByRole("button", { name: "Submit" }));

    expect(onSubmit.mock.calls[0][0].dob).toBeNull();
  });

  it("has no axe violations", async () => {
    const { container } = renderWithForm(
      <DatePickerField id="start" label="Start date" />,
    );
    await expectNoAxeViolations(container);
  });
});
