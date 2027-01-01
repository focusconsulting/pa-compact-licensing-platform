import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, it, expect, vi } from "vitest";

import { DateFields } from "./DateFields";
import { renderWithForm } from "../tests/util";
import { expectNoAxeViolations } from "../tests/axe";

describe("the month, day, and year fields for a date", () => {
  // Each input's label is the optional `name` followed by "Month", "Day", or "Year", so these
  // tests match on that last word.

  it("shows inputs for the month, day, and year", () => {
    renderWithForm(<DateFields id="some-id" />);
    expect(screen.getByRole("combobox", { name: /Month/ })).toBeInstanceOf(
      HTMLSelectElement,
    );
    expect(screen.getByRole("textbox", { name: /Day/ })).toBeInstanceOf(
      HTMLInputElement,
    );
    expect(screen.getByRole("textbox", { name: /Year/ })).toBeInstanceOf(
      HTMLInputElement,
    );
  });

  it("requires the month, day, and year when not told they are optional", () => {
    renderWithForm(<DateFields id="some-id" />);
    expect(screen.getByRole("combobox", { name: /Month/ })).toBeRequired();
    expect(screen.getByRole("textbox", { name: /Day/ })).toBeRequired();
    expect(screen.getByRole("textbox", { name: /Year/ })).toBeRequired();
  });

  it("is not required when month, day, and year are optional", () => {
    renderWithForm(
      <DateFields id="some-id" optionalYear optionalMonth optionalDay />,
    );
    expect(screen.getByRole("combobox", { name: /Month/ })).not.toBeRequired();
    expect(screen.getByRole("textbox", { name: /Day/ })).not.toBeRequired();
    expect(screen.getByRole("textbox", { name: /Year/ })).not.toBeRequired();
  });

  it("fills month, day, and year from the date already in the form", () => {
    renderWithForm(<DateFields id="some-id" />, {
      defaultValues: { "some-id": "2025-01-10" },
    });
    expect(screen.getByRole("combobox", { name: /Month/ })).toHaveValue("01");
    expect(screen.getByRole("textbox", { name: /Day/ })).toHaveValue("10");
    expect(screen.getByRole("textbox", { name: /Year/ })).toHaveValue("2025");
  });

  it("submits the month, day, and year entered as one YYYY-MM-DD date", async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn();
    renderWithForm(<DateFields id="some-id" />, {
      defaultValues: { "some-id": "2025-01-10" },
      onSubmit,
    });

    await user.clear(screen.getByRole("textbox", { name: /Day/ }));
    await user.type(screen.getByRole("textbox", { name: /Day/ }), "20");
    await user.clear(screen.getByRole("textbox", { name: /Year/ }));
    await user.type(screen.getByRole("textbox", { name: /Year/ }), "2026");
    await user.selectOptions(
      screen.getByRole("combobox", { name: /Month/ }),
      "02",
    );

    await user.click(screen.getByRole("button", { name: "Submit" }));
    expect(onSubmit).toHaveBeenCalledWith(
      expect.objectContaining({ "some-id": "2026-02-20" }),
    );
  });

  it("has no accessibility errors", async () => {
    const { container } = renderWithForm(
      <DateFields id="dob" name="Date of birth" />,
    );
    await expectNoAxeViolations(container);
  });
});
