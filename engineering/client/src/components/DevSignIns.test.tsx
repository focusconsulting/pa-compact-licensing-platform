import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { listMockUsers } from "src/lib/devSignIns";
import { expectNoAxeViolations } from "src/tests/axe";
import DevSignIns from "./DevSignIns";

vi.mock("src/lib/devSignIns");

beforeEach(() => {
  vi.clearAllMocks();
});

describe("DevSignIns", () => {
  it("lists the users of the entry's pool in the Cognito mock under a heading", async () => {
    vi.mocked(listMockUsers).mockResolvedValue([
      "avery.active@demo.example",
      "kansas.staff@demo.example",
    ]);
    const { container } = render(<DevSignIns entry="pa" onPick={vi.fn()} />);

    expect(listMockUsers).toHaveBeenCalledWith("pa");
    expect(
      screen.getByRole("heading", { level: 2, name: "Seeded users" }),
    ).toBeInTheDocument();
    const users = await screen.findAllByRole("listitem");
    expect(users.map((user) => user.textContent)).toEqual([
      "avery.active@demo.example",
      "kansas.staff@demo.example",
    ]);
    await expectNoAxeViolations(container);
  });

  it("calls onPick with the email of the user clicked", async () => {
    vi.mocked(listMockUsers).mockResolvedValue([
      "avery.active@demo.example",
      "kansas.staff@demo.example",
    ]);
    const onPick = vi.fn();
    render(<DevSignIns entry="staff" onPick={onPick} />);

    await userEvent.click(
      await screen.findByRole("button", { name: "kansas.staff@demo.example" }),
    );

    expect(onPick).toHaveBeenCalledExactlyOnceWith("kansas.staff@demo.example");
  });

  it("shows an error message and no list when the Cognito mock cannot be reached", async () => {
    vi.mocked(listMockUsers).mockRejectedValue(new Error("offline"));
    render(<DevSignIns entry="staff" onPick={vi.fn()} />);

    expect(
      await screen.findByText("The local Cognito mock did not list its users."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("list")).toBeNull();
  });

  // Protects against updating a component that is no longer on the page.
  it.each([
    ["answers", () => Promise.resolve(["avery.active@demo.example"])],
    ["fails", () => Promise.reject(new Error("offline"))],
  ])(
    "renders nothing when the mock %s after the component is unmounted",
    async (_, listUsers) => {
      vi.mocked(listMockUsers).mockImplementation(listUsers);
      const { unmount, container } = render(
        <DevSignIns entry="staff" onPick={vi.fn()} />,
      );
      unmount();

      await new Promise((resolve) => {
        setTimeout(resolve, 0);
      });

      expect(container).toBeEmptyDOMElement();
    },
  );
});
