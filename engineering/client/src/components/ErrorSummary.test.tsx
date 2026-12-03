import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { expectNoAxeViolations } from "src/tests/axe";
import ErrorSummary from "./ErrorSummary";

const ITEMS = [
  { id: "city", message: "Enter your city." },
  { id: "zip", message: "Enter your ZIP code." },
];

function Form() {
  return (
    <>
      <ErrorSummary heading="Complete these items to continue:" items={ITEMS} />
      <input id="city" aria-label="City" />
      <input id="zip" aria-label="ZIP code" />
    </>
  );
}

describe("ErrorSummary", () => {
  it("lists what to fix under its heading, announced at once", async () => {
    const { container } = render(<Form />);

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

  it("takes focus when it appears", () => {
    render(<Form />);

    expect(screen.getByRole("alert").parentElement).toHaveFocus();
  });

  it("moves focus to the input an item names", async () => {
    render(<Form />);

    await userEvent.click(
      screen.getByRole("link", { name: "Enter your ZIP code." }),
    );

    expect(screen.getByLabelText("ZIP code")).toHaveFocus();
  });
});
