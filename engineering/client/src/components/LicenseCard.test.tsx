import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { CardGroup } from "@trussworks/react-uswds";

import { expectNoAxeViolations } from "src/tests/axe";
import CardActionMenu from "./CardActionMenu";
import LicenseCard, { type LicenseCardProps } from "./LicenseCard";

const ACTIVE_LICENSE: LicenseCardProps = {
  state: "Sample State",
  number: "PA-000123",
  status: "active",
  expires: "2027-06-30",
};

function renderLicenseCard(props: Partial<LicenseCardProps> = {}) {
  return render(
    <CardGroup>
      <LicenseCard
        state={props.state ?? ACTIVE_LICENSE.state}
        number={props.number ?? ACTIVE_LICENSE.number}
        status={props.status ?? ACTIVE_LICENSE.status}
        expires={props.expires ?? ACTIVE_LICENSE.expires}
        view={props.view}
        discipline={props.discipline}
        note={props.note}
        actions={props.actions}
      />
    </CardGroup>,
  );
}

describe("the card for a state license", () => {
  it("names the state and shows the license's number and expiry", async () => {
    const { container } = renderLicenseCard();

    expect(
      screen.getByRole("heading", { level: 3, name: "Sample State" }),
    ).toBeInTheDocument();
    expect(screen.getByText("PA-000123")).toBeInTheDocument();
    expect(screen.getByText("Jun 30, 2027")).toBeInTheDocument();
    expect(screen.queryByText(/Discipline status/)).toBeNull();
    await expectNoAxeViolations(container);
  });

  it("shows an encumbered license as Inactive to the public and as Encumbered to staff", () => {
    renderLicenseCard({ status: "encumbered" });
    expect(screen.getByText("Inactive")).toBeInTheDocument();

    renderLicenseCard({ status: "encumbered", view: "staff" });
    expect(screen.getByText("Encumbered")).toBeInTheDocument();
  });

  it("shows the discipline status, the note, and the actions menu when given them", () => {
    renderLicenseCard({
      discipline: "Probation",
      note: "Under review by the board.",
      actions: (
        <CardActionMenu
          record="Sample State license"
          actions={[
            { key: "report", label: "Report discipline", onSelect: vi.fn() },
          ]}
        />
      ),
    });

    expect(screen.getByText("Probation")).toBeInTheDocument();
    expect(screen.getByText("Under review by the board.")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Actions for Sample State license" }),
    ).toBeInTheDocument();
  });
});
