import { describe, expect, it } from "vitest";
import { render, screen, within } from "@testing-library/react";

import { expectNoAxeViolations } from "src/tests/axe";
import AlertBanner from "./AlertBanner";
import CaseLayout, { CaseSection } from "./CaseLayout";

const BREADCRUMBS = [
  { label: "Home", href: "/" },
  { label: "Applications to review", href: "/applications" },
];

/** Renders the layout for Jordan Sample's application with a subtitle and two sections. */
function renderCaseLayoutWithTwoSections() {
  return render(
    <CaseLayout
      breadcrumbs={BREADCRUMBS}
      title="Jordan Sample"
      subtitle="Received Oct 14, 2026"
    >
      <CaseSection heading="License details">
        <p>PA-000123</p>
      </CaseSection>
      <CaseSection heading="Your review">
        <p>Decide.</p>
      </CaseSection>
    </CaseLayout>,
  );
}

describe("the layout of a page about one application or one PA's record", () => {
  it("links each breadcrumb it is given to its address", async () => {
    const { container } = renderCaseLayoutWithTwoSections();

    const breadcrumbs = screen.getByRole("navigation", { name: "Breadcrumbs" });
    expect(
      within(breadcrumbs)
        .getAllByRole("link")
        .map((link) => [link.textContent, link.getAttribute("href")]),
    ).toEqual([
      ["Home", "/"],
      ["Applications to review", "/applications"],
    ]);
    await expectNoAxeViolations(container);
  });

  it("ends the breadcrumbs with the title, marked as the current page", () => {
    renderCaseLayoutWithTwoSections();

    const breadcrumbs = screen.getByRole("navigation", { name: "Breadcrumbs" });
    expect(
      within(breadcrumbs).getByText("Jordan Sample").closest("li"),
    ).toHaveAttribute("aria-current", "page");
  });

  it("shows the title as the level 1 heading, with the subtitle", () => {
    renderCaseLayoutWithTwoSections();

    expect(
      screen.getByRole("heading", { level: 1, name: "Jordan Sample" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Received Oct 14, 2026")).toBeInTheDocument();
  });

  it("gives each section a level 2 heading", () => {
    renderCaseLayoutWithTwoSections();

    expect(
      screen
        .getAllByRole("heading", { level: 2 })
        .map((heading) => heading.textContent),
    ).toEqual(["License details", "Your review"]);
  });

  it("ends the breadcrumbs in the record's name when the title is something else", () => {
    render(
      <CaseLayout
        breadcrumbs={BREADCRUMBS}
        title="Withdraw Jordan Sample's application?"
        recordName="Jordan Sample"
      >
        <p>Confirm.</p>
      </CaseLayout>,
    );

    expect(screen.getByText("Jordan Sample").closest("li")).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(
      "Withdraw Jordan Sample's application?",
    );
  });

  it("puts the notice above the title", () => {
    render(
      <CaseLayout
        breadcrumbs={BREADCRUMBS}
        notice={<p>Rescission recorded</p>}
        title="Jordan Sample"
      >
        <p>Details.</p>
      </CaseLayout>,
    );

    expect(screen.getByText("Rescission recorded").nextElementSibling).toBe(
      screen.getByRole("heading", { level: 1 }),
    );
  });

  it("puts the banner directly under the title when there is no subtitle", () => {
    render(
      <CaseLayout
        breadcrumbs={BREADCRUMBS}
        title="Jordan Sample"
        banner={
          <AlertBanner type="info" slim>
            Note.
          </AlertBanner>
        }
      >
        <CaseSection heading="History">
          <p>None.</p>
        </CaseSection>
      </CaseLayout>,
    );

    const title = screen.getByRole("heading", { level: 1 });
    expect(title.nextElementSibling).toHaveClass("usa-alert");
  });

  it("shows a breadcrumb with no address as plain text", () => {
    render(
      <CaseLayout
        breadcrumbs={[{ label: "Home", href: "/" }, { label: "PA records" }]}
        title="Jordan Sample"
      >
        <p>The record</p>
      </CaseLayout>,
    );

    const breadcrumbs = screen.getByRole("navigation", { name: "Breadcrumbs" });
    expect(
      within(breadcrumbs)
        .getAllByRole("link")
        .map((link) => link.textContent),
    ).toEqual(["Home"]);
    expect(within(breadcrumbs).getByText("PA records")).toBeInTheDocument();
  });
});
