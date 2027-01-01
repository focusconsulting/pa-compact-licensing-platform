import { describe, it, expect } from "vitest";
import { screen } from "@testing-library/react";

import country from "src/i18n/en/country.json";
import CountryField from "./CountryField";
import { renderWithForm } from "../tests/util";
import { expectNoAxeViolations } from "../tests/axe";

describe("the list of countries to choose from", () => {
  it("shows a list to choose from", () => {
    renderWithForm(<CountryField id="country" label="Country" />);
    expect(
      screen.getByRole("combobox", { name: /Country/ }),
    ).toBeInTheDocument();
  });

  it("offers every country in the translations", () => {
    renderWithForm(<CountryField id="country" label="Country" />);
    const select = screen.getByRole("combobox", { name: /Country/ });
    // One more than the countries, for the "- Select -" placeholder.
    expect(select.querySelectorAll("option")).toHaveLength(
      country.countries.length + 1,
    );
  });

  it("is not required when not given the required flag", () => {
    renderWithForm(<CountryField id="country" label="Country" />);
    expect(
      screen.getByRole("combobox", { name: /Country/ }),
    ).not.toBeRequired();
  });

  it("is required when given the required flag", () => {
    renderWithForm(<CountryField id="country" label="Country" required />);
    expect(screen.getByRole("combobox", { name: /Country/ })).toBeRequired();
  });

  it("offers former countries of birth only with the birthCountry flag", () => {
    const { unmount } = renderWithForm(
      <CountryField id="country" label="Country" />,
    );
    expect(
      screen.queryByRole("option", { name: "Yugoslavia" }),
    ).not.toBeInTheDocument();
    unmount();

    renderWithForm(<CountryField id="country" label="Country" birthCountry />);
    expect(
      screen.getByRole("option", { name: "Yugoslavia" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("option", { name: "Afghanistan" }),
    ).toBeInTheDocument();
  });

  // axe walks all ~200 country options, which can outlast Vitest's
  // 5-second default on a CI runner.
  it("has no accessibility errors", { timeout: 30_000 }, async () => {
    const { container } = renderWithForm(
      <CountryField id="country" label="Country" />,
    );
    await expectNoAxeViolations(container);
  });
});
