import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { CardGroup } from "@trussworks/react-uswds";

import { expectNoAxeViolations } from "src/tests/axe";
import PrivilegeCard, { type PrivilegeCardProps } from "./PrivilegeCard";

const ACTIVE_KANSAS_PRIVILEGE: PrivilegeCardProps = {
  state: "Kansas",
  number: "PA-KS-000001",
  status: "active",
  activeFrom: "2026-11-02",
  expires: "2027-06-30",
};

function renderCard(props: Partial<PrivilegeCardProps> = {}) {
  return render(
    <CardGroup>
      <PrivilegeCard
        state={ACTIVE_KANSAS_PRIVILEGE.state}
        number={ACTIVE_KANSAS_PRIVILEGE.number}
        status={props.status ?? ACTIVE_KANSAS_PRIVILEGE.status}
        activeFrom={ACTIVE_KANSAS_PRIVILEGE.activeFrom}
        expires={
          "expires" in props ? props.expires : ACTIVE_KANSAS_PRIVILEGE.expires
        }
        view={props.view}
        inactiveQualifier={props.inactiveQualifier}
        discipline={props.discipline}
        detailsHref={props.detailsHref}
      />
    </CardGroup>,
  );
}

describe("PrivilegeCard", () => {
  it("shows the state as a heading, the privilege's number and start date, and a link to its details", async () => {
    const { container } = renderCard({ detailsHref: "/privileges/1" });

    expect(
      screen.getByRole("heading", { level: 3, name: "Kansas" }),
    ).toBeInTheDocument();
    expect(screen.getByText("PA-KS-000001")).toBeInTheDocument();
    expect(screen.getByText("Nov 2, 2026")).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "View details for Kansas" }),
    ).toHaveAttribute("href", "/privileges/1");
    await expectNoAxeViolations(container);
  });

  it("shows an active privilege's expiry date, not in red", () => {
    renderCard();

    expect(screen.getByText("Active")).toBeInTheDocument();
    expect(screen.getByText("Expires: Jun 30, 2027")).not.toHaveClass(
      "text-error-dark",
    );
  });

  it("marks an expired privilege's date in red", () => {
    renderCard({ status: "expired" });

    expect(screen.getByText("Inactive")).toBeInTheDocument();
    expect(screen.getByText("Expired: Jun 30, 2027")).toHaveClass(
      "text-error-dark",
    );
  });

  it('shows only "Expired" for an expired privilege with no expiry date', () => {
    renderCard({ status: "expired", expires: null });

    expect(screen.getByText("Inactive")).toBeInTheDocument();
    expect(screen.getByText("Expired")).toHaveClass("text-error-dark");
  });

  it("shows no expiry line for an active privilege with no expiry date", () => {
    renderCard({ expires: null });

    expect(screen.queryByText(/Expires/)).toBeNull();
  });

  it('shows staff "Deactivated" for an inactive privilege', () => {
    renderCard({ status: "inactive", view: "staff" });

    expect(screen.getByText("Deactivated")).toBeInTheDocument();
  });

  it('shows only "Inactive" for an inactive privilege when inactiveQualifier is false', () => {
    renderCard({ status: "inactive", inactiveQualifier: false });

    expect(screen.getByText("Inactive")).toBeInTheDocument();
    expect(screen.queryByText("Deactivated")).toBeNull();
  });

  it("shows staff an encumbered privilege as Encumbered with its discipline, and no expiry line or details link", () => {
    renderCard({
      status: "encumbered",
      view: "staff",
      discipline: "Suspension",
    });

    expect(screen.getByText("Encumbered")).toBeInTheDocument();
    expect(screen.queryByText(/Expires|Expired|Deactivated/)).toBeNull();
    expect(screen.getByText("Suspension")).toBeInTheDocument();
    expect(screen.queryByRole("link")).toBeNull();
  });
});
