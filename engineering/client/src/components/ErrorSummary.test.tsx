import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { expectNoAxeViolations } from "src/tests/axe";
import ErrorSummary from "./ErrorSummary";

const CITY_AND_ZIP_ERRORS = [
  { id: "city", message: "Enter your city." },
  { id: "zip", message: "Enter your ZIP code." },
];

function FormWithErrorSummary() {
  return (
    <>
      <ErrorSummary
        heading="Complete these items to continue:"
        items={CITY_AND_ZIP_ERRORS}
      />
      <input id="city" aria-label="City" />
      <input id="zip" aria-label="ZIP code" />
    </>
  );
}

describe("the list of errors at the top of a form", () => {
  it("lists each error as a link under its heading, in the alert role", async () => {
    const { container } = render(<FormWithErrorSummary />);

    expect(screen.getByRole("alert")).toHaveClass("usa-alert--error");
    expect(
      screen.getByRole("heading", {
        level: 2,
        name: "Complete these items to continue:",
      }),
    ).toBeInTheDocument();
    expect(screen.getAllByRole("link").map((link) => link.textContent)).toEqual(
      ["Enter your city.", "Enter your ZIP code."],
    );
    await expectNoAxeViolations(container);
  });

  it("takes keyboard focus when it appears", () => {
    render(<FormWithErrorSummary />);

    expect(screen.getByRole("alert").parentElement).toHaveFocus();
  });

  it("moves focus to an error's input when its link is clicked", async () => {
    render(<FormWithErrorSummary />);

    await userEvent.click(
      screen.getByRole("link", { name: "Enter your ZIP code." }),
    );

    expect(screen.getByLabelText("ZIP code")).toHaveFocus();
  });
});
