import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { changePassword } from "src/lib/auth";
import { expectNoAxeViolations } from "src/tests/axe";
import { signInAsPa } from "src/tests/profile";
import Page from "./page";

vi.mock("src/lib/auth", async (importOriginal) => ({
  ...(await importOriginal<typeof import("src/lib/auth")>()),
  getCurrentSession: vi.fn(),
  changePassword: vi.fn(),
}));
vi.mock("src/contexts/AuthContext");
const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

function cognitoError(code: string): Error {
  return Object.assign(new Error(code), { code });
}

beforeEach(() => {
  vi.clearAllMocks();
  signInAsPa();
  vi.mocked(changePassword).mockResolvedValue(undefined);
});

async function typeInto(label: RegExp, value: string) {
  if (value) await userEvent.type(await screen.findByLabelText(label), value);
}

async function changeFrom(current: string, next: string, confirm = next) {
  await typeInto(/^Current password/, current);
  await typeInto(/^New password/, next);
  await typeInto(/^Confirm new password/, confirm);
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
}

describe("Change your password", () => {
  it("passes the accessibility scan", async () => {
    const { container } = render(<Page />);

    await screen.findByLabelText(/^Current password/);
    await expectNoAxeViolations(container);
  });

  it("changes the password and goes back to the profile", async () => {
    render(<Page />);

    await changeFrom("OldPassw0rd!", "NewPassw0rd!");

    expect(changePassword).toHaveBeenCalledWith("OldPassw0rd!", "NewPassw0rd!");
    await waitFor(() =>
      expect(push).toHaveBeenCalledWith("/profile?saved=password"),
    );
  });

  it.each([
    [
      "the current password is empty",
      "",
      "NewPassw0rd!",
      "NewPassw0rd!",
      /^Current password/,
      "Enter your current password.",
    ],
    [
      "the new password is empty",
      "OldPassw0rd!",
      "",
      "",
      /^New password/,
      "Enter a new password.",
    ],
    [
      "the two new passwords differ",
      "OldPassw0rd!",
      "NewPassw0rd!",
      "OtherPassw0rd!",
      /^Confirm new password/,
      "The passwords do not match.",
    ],
  ])(
    "says what to fix, without asking Cognito, when %s",
    async (_case, current, next, confirm, field, message) => {
      render(<Page />);

      await changeFrom(current, next, confirm);

      expect(await screen.findByLabelText(field)).toHaveAccessibleDescription(
        expect.stringContaining(message),
      );
      expect(changePassword).not.toHaveBeenCalled();
    },
  );

  it.each([
    [
      "NotAuthorizedException",
      /^Current password/,
      "The current password is incorrect.",
    ],
    [
      "LimitExceededException",
      /^Current password/,
      "Too many attempts. Wait a few minutes and try again.",
    ],
    [
      "InvalidPasswordException",
      /^New password/,
      "The password does not meet the requirements.",
    ],
  ])(
    "says beside the field what to fix when Cognito answers %s",
    async (code, field, message) => {
      vi.mocked(changePassword).mockRejectedValue(cognitoError(code));
      render(<Page />);

      await changeFrom("OldPassw0rd!", "NewPassw0rd!");

      expect(await screen.findByLabelText(field)).toHaveAccessibleDescription(
        expect.stringContaining(message),
      );
      expect(push).not.toHaveBeenCalled();
    },
  );

  it("says when the password couldn't be changed for another reason", async () => {
    vi.mocked(changePassword).mockRejectedValue(new Error("Network error"));
    render(<Page />);

    await changeFrom("OldPassw0rd!", "NewPassw0rd!");

    expect(
      await screen.findByText("We couldn't save your changes. Try again."),
    ).toBeVisible();
  });
});
