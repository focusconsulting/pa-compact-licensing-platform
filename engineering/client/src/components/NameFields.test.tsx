import { screen } from "@testing-library/react";
import { describe, it, expect } from "vitest";

import NameFields from "./NameFields";
import { renderWithForm } from "../tests/util";
import { expectNoAxeViolations } from "../tests/axe";

describe("the fields for a person's name", () => {
  it("shows fields for the first, middle, and last name", () => {
    renderWithForm(<NameFields label="Legal Name" />);
    expect(
      screen.getByRole("textbox", { name: /First name/ }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("textbox", { name: /Middle name/ }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("textbox", { name: /Last name/ }),
    ).toBeInTheDocument();
  });

  it("names the group of fields with the legend it is given", () => {
    renderWithForm(<NameFields label="Legal Name" />);
    expect(
      screen.getByRole("group", { name: "Legal Name" }),
    ).toBeInTheDocument();
  });

  it("makes first and last name required, middle name optional", () => {
    renderWithForm(<NameFields label="Legal Name" />);
    expect(screen.getByRole("textbox", { name: /First name/ })).toBeRequired();
    expect(screen.getByRole("textbox", { name: /Last name/ })).toBeRequired();
    expect(
      screen.getByRole("textbox", { name: /Middle name/ }),
    ).not.toBeRequired();
  });

  it("starts each field's id with the id prefix when given one", () => {
    renderWithForm(<NameFields id="applicant" label="Legal Name" />);
    expect(screen.getByRole("textbox", { name: /First name/ })).toHaveAttribute(
      "id",
      "applicantFirstName",
    );
    expect(screen.getByRole("textbox", { name: /Last name/ })).toHaveAttribute(
      "id",
      "applicantLastName",
    );
  });

  it("gives the fields their default ids when given no id prefix", () => {
    renderWithForm(<NameFields label="Legal Name" />);
    expect(screen.getByRole("textbox", { name: /First name/ })).toHaveAttribute(
      "id",
      "firstName",
    );
    expect(screen.getByRole("textbox", { name: /Last name/ })).toHaveAttribute(
      "id",
      "lastName",
    );
  });

  it("shows three text inputs inside the group", () => {
    renderWithForm(<NameFields label="Legal Name" />);
    const fieldset = screen.getByRole("group", { name: "Legal Name" });
    const inputs = fieldset.querySelectorAll("input");
    expect(inputs).toHaveLength(3);
  });

  it("has no accessibility errors", async () => {
    const { container } = renderWithForm(
      <NameFields id="name" label="Legal name" />,
    );
    await expectNoAxeViolations(container);
  });
});
