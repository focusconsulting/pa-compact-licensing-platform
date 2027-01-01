import { describe, it, expect } from "vitest";
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import AddressFields from "./AddressFields";
import { renderWithForm } from "../tests/util";
import { expectNoAxeViolations } from "../tests/axe";

describe("the fields for an address", () => {
  it("names the group of fields with the label it is given", () => {
    renderWithForm(
      <AddressFields
        id="home"
        label="Home Address"
        hint="Enter your address"
      />,
    );
    expect(
      screen.getByRole("group", { name: /Home Address/ }),
    ).toBeInTheDocument();
  });

  it("shows text inputs for address line 1 and line 2", () => {
    renderWithForm(
      <AddressFields
        id="home"
        label="Home Address"
        hint="Enter your address"
      />,
    );
    expect(
      screen.getByRole("textbox", { name: /Address line 1/i }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("textbox", { name: /Address line 2/i }),
    ).toBeInTheDocument();
  });

  it("shows inputs for the city, state, and ZIP code", () => {
    renderWithForm(
      <AddressFields
        id="home"
        label="Home Address"
        hint="Enter your address"
      />,
    );
    expect(screen.getByRole("textbox", { name: /City/i })).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: /State/i })).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: /Zip/i })).toBeInTheDocument();
  });

  it("shows a list of countries to choose from", () => {
    renderWithForm(
      <AddressFields
        id="home"
        label="Home Address"
        hint="Enter your address"
      />,
    );
    expect(screen.getByRole("combobox")).toBeInTheDocument();
  });

  it("shows the hint it is given", () => {
    renderWithForm(
      <AddressFields
        id="home"
        label="Home Address"
        hint="Enter your mailing address"
      />,
    );
    expect(screen.getByText("Enter your mailing address")).toBeInTheDocument();
  });

  it("shows what is typed in address line 1", async () => {
    const user = userEvent.setup();
    renderWithForm(<AddressFields id="addr" label="Address" hint="hint" />);

    const line1Input = screen.getByRole("textbox", { name: /Address line 1/i });
    await user.type(line1Input, "123 Main St");

    expect(line1Input).toHaveValue("123 Main St");
  });

  it("shows what is typed in address line 2", async () => {
    const user = userEvent.setup();
    renderWithForm(<AddressFields id="addr" label="Address" hint="" />);

    await user.type(document.getElementById("addrLine2")!, "Apt 2");

    expect(document.getElementById("addrLine2")).toHaveValue("Apt 2");
  });

  it("keeps the input empty when address line 1 is cleared", async () => {
    const user = userEvent.setup();
    renderWithForm(<AddressFields id="addr" label="Address" hint="" />);

    const line1Input = screen.getByRole("textbox", { name: /Address line 1/i });
    await user.type(line1Input, "1");
    await user.clear(line1Input);

    expect(line1Input).toHaveValue("");
  });

  // axe walks all ~200 country options, which can outlast Vitest's
  // 5-second default on a CI runner.
  it("has no accessibility errors", { timeout: 30_000 }, async () => {
    const { container } = renderWithForm(
      <AddressFields
        id="addr"
        label="Mailing address"
        hint="Where we send letters"
      />,
    );
    await expectNoAxeViolations(container);
  });
});
