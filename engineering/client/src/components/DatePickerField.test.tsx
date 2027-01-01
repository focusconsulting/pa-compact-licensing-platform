import { describe, it, expect, vi } from "vitest";
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import DatePickerField from "./DatePickerField";
import { renderWithForm } from "../tests/util";
import { expectNoAxeViolations } from "../tests/axe";

/** The text input a person types the date in, which carries the field's `id`. */
function getDateTextInputById(id: string) {
  return document.getElementById(id) as HTMLInputElement;
}

describe("the date field with a calendar", () => {
  it("shows the label it is given", () => {
    renderWithForm(<DatePickerField id="dob" label="Date of birth" />);
    expect(screen.getByText("Date of birth")).toBeInTheDocument();
  });

  it("shows the hint when given one", () => {
    renderWithForm(
      <DatePickerField id="dob" label="Date of birth" hint="MM/DD/YYYY" />,
    );
    expect(screen.getByText("MM/DD/YYYY")).toBeInTheDocument();
  });

  it("shows no hint when given none", () => {
    renderWithForm(<DatePickerField id="dob" label="Date of birth" />);
    expect(screen.queryByText("MM/DD/YYYY")).not.toBeInTheDocument();
  });

  it("says the field is optional when given the optional flag", () => {
    renderWithForm(<DatePickerField id="dob" label="Date of birth" optional />);
    expect(screen.getByText(/Optional/i)).toBeInTheDocument();
  });

  it("shows a date already in the form as MM/DD/YYYY", () => {
    renderWithForm(<DatePickerField id="dob" label="Date of birth" />, {
      defaultValues: { dob: "2000-01-15" },
    });

    expect(getDateTextInputById("dob")).toHaveValue("01/15/2000");
  });

  // The field sets its value to null when it is removed from a form.
  it("is removed from a form without an error", () => {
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

    await user.type(getDateTextInputById("dob"), "01/15/2000");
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
    const input = getDateTextInputById("dob");

    await user.type(input, "01/15/2000");
    await user.clear(input);
    await user.click(screen.getByRole("button", { name: "Submit" }));

    expect(onSubmit.mock.calls[0][0].dob).toBeNull();
  });

  it("has no accessibility errors", async () => {
    const { container } = renderWithForm(
      <DatePickerField id="start" label="Start date" />,
    );
    await expectNoAxeViolations(container);
  });
});
