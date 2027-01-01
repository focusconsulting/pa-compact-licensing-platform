import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { listMockUsers } from "src/lib/devSignIns";
import { expectNoAxeViolations } from "src/tests/axe";
import DevSignIns from "./DevSignIns";

vi.mock("src/lib/devSignIns");

beforeEach(() => {
  vi.clearAllMocks();
});

// The Cognito mock is the local service that stands in for Cognito in development.
describe("the list of the Cognito mock's users under a sign-in form", () => {
  it('lists the Cognito mock\'s users for the PA sign-in page under the heading "Seeded users"', async () => {
    vi.mocked(listMockUsers).mockResolvedValue([
      "avery.active@demo.example",
      "kansas.staff@demo.example",
    ]);
    const { container } = render(<DevSignIns entry="pa" onPick={vi.fn()} />);

    expect(vi.mocked(listMockUsers).mock.calls).toEqual([["pa"]]);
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

  // Protects against a slow answer for one sign-in page replacing the list for the other.
  it.each([
    ["answers", () => Promise.resolve(["avery.active@demo.example"])],
    ["fails", () => Promise.reject(new Error("offline"))],
  ])(
    "shows neither users nor an error for the PA sign-in page when the Cognito mock %s after the list has changed to the staff sign-in page's",
    async (_answersOrFails, endRequestForPaUsers) => {
      let startEndingRequestForPaUsers = () => {};
      const requestForPaUsers = new Promise<void>((resolve) => {
        startEndingRequestForPaUsers = resolve;
      }).then(endRequestForPaUsers);
      const requestForStaffUsersThatNeverEnds = new Promise<string[]>(() => {});
      vi.mocked(listMockUsers)
        .mockReturnValueOnce(requestForPaUsers)
        .mockReturnValueOnce(requestForStaffUsersThatNeverEnds);
      const { rerender } = render(<DevSignIns entry="pa" onPick={vi.fn()} />);

      rerender(<DevSignIns entry="staff" onPick={vi.fn()} />);
      await act(async () => {
        startEndingRequestForPaUsers();
        await requestForPaUsers.catch(() => {});
      });

      expect(screen.queryByRole("list")).toBeNull();
      expect(
        screen.queryByText("The local Cognito mock did not list its users."),
      ).toBeNull();
    },
  );
});
