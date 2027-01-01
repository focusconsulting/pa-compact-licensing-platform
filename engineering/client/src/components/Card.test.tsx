import { render, screen } from "@testing-library/react";
import { describe, it, expect } from "vitest";

import Card from "./Card";
import { expectNoAxeViolations } from "../tests/axe";

describe("a card around other content", () => {
  it("shows the content it is given", () => {
    render(<Card>Card content</Card>);
    expect(screen.getByText("Card content")).toBeInTheDocument();
  });

  it("has the card style classes when given no className", () => {
    render(<Card>Content</Card>);
    const card = screen.getByText("Content");
    expect(card).toHaveClass("bg-white", "padding-4", "shadow-2", "radius-lg");
  });

  it("adds a custom className to the default classes", () => {
    render(<Card className="custom-class">Content</Card>);
    const card = screen.getByText("Content");
    expect(card).toHaveClass("custom-class");
    expect(card).toHaveClass("bg-white");
  });

  it("has no accessibility errors", async () => {
    const { container } = render(<Card>Content</Card>);
    await expectNoAxeViolations(container);
  });
});
