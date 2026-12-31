import { screen } from "@testing-library/react";
import { describe, it, expect } from "vitest";

import { TextField } from "./TextField";
import { renderWithForm } from "../tests/util";
import { expectNoAxeViolations } from "../tests/axe";

describe("a text field", () => {
  it("shows its label, and carries the id it is given", () => {
    renderWithForm(<TextField id="some-id" label="some-name" />);
    const field = screen.getByRole("textbox", { name: /some-name/ });
    expect(field).toBeInstanceOf(HTMLInputElement);
    expect(field).toHaveAttribute("id", "some-id");
  });

  it("is required when not given the optional flag", () => {
    renderWithForm(<TextField id="some-id" label="some-name" />);
    expect(screen.getByRole("textbox", { name: /some-name/ })).toBeRequired();
  });

  it('is not required, and is labelled "(optional)", when optional', () => {
    renderWithForm(<TextField id="middle" label="Middle name" optional />);
    expect(
      screen.getByRole("textbox", { name: /Middle name/ }),
    ).not.toBeRequired();
    expect(screen.getByText("(optional)")).toBeInTheDocument();
  });

  it('does not label an optional field "(optional)" when showOptional is false', () => {
    renderWithForm(
      <TextField id="last" label="Last name" optional showOptional={false} />,
    );
    const field = screen.getByRole("textbox", { name: "Last name" });
    expect(field).not.toBeRequired();
    expect(screen.queryByText("(optional)")).not.toBeInTheDocument();
  });

  it("shows the hint when given one", () => {
    renderWithForm(
      <TextField id="some-id" label="some-name" hint="some-hint" />,
    );
    const hint = screen.getByText("some-hint");
    expect(hint).toHaveClass("usa-hint");
  });

  it("shows the value it is given", () => {
    renderWithForm(
      <TextField
        id="some-id"
        label="some-name"
        value="hello"
        onChange={() => {}}
      />,
    );
    expect(
      screen.getByRole("textbox", { name: /some-name/ }),
    ).toHaveDisplayValue("hello");
  });

  it("is disabled when given the disabled flag", () => {
    renderWithForm(<TextField id="some-id" label="some-name" disabled />);
    expect(screen.getByRole("textbox", { name: /some-name/ })).toBeDisabled();
  });

  it("has no accessibility errors", async () => {
    const { container } = renderWithForm(
      <TextField id="first" label="First name" hint="As on your licence" />,
    );
    await expectNoAxeViolations(container);
  });
});
