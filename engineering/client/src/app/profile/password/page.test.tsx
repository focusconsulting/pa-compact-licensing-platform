import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { changePassword } from "src/lib/auth";
import { expectNoAxeViolations } from "src/tests/axe";
import { makeCognitoError } from "src/tests/cognito";
import { signInAsPa } from "src/tests/signIn";
import Page from "./page";

vi.mock("src/lib/auth", async (importOriginal) => ({
  ...(await importOriginal<typeof import("src/lib/auth")>()),
  getCurrentSession: vi.fn(),
  changePassword: vi.fn(),
}));
vi.mock("src/contexts/AuthContext");
const routerPush = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: routerPush }) }));

beforeEach(() => {
  vi.clearAllMocks();
  signInAsPa();
  vi.mocked(changePassword).mockResolvedValue(undefined);
});

/** Types `text` into the field whose label matches `label`; types nothing when `text` is empty. */
async function typeIntoFieldLabelled(label: RegExp, text: string) {
  if (text) await userEvent.type(await screen.findByLabelText(label), text);
}

/**
 * Fills in the three password fields and presses Save. The new password is typed again as its
 * confirmation unless `confirmationOfNewPassword` gives other text. An empty value leaves its
 * field empty.
 */
async function typePasswordsAndPressSave(
  currentPassword: string,
  newPassword: string,
  confirmationOfNewPassword = newPassword,
) {
  await typeIntoFieldLabelled(/^Current password/, currentPassword);
  await typeIntoFieldLabelled(/^New password/, newPassword);
  await typeIntoFieldLabelled(
    /^Confirm new password/,
    confirmationOfNewPassword,
  );
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
}

describe("the page where a person changes their password", () => {
  it("has no accessibility errors", async () => {
    const { container } = render(<Page />);

    await screen.findByLabelText(/^Current password/);
    await expectNoAxeViolations(container);
  });

  it("asks Cognito to change the current password to the new one when the person presses Save", async () => {
    render(<Page />);

    await typePasswordsAndPressSave("OldPassw0rd!", "NewPassw0rd!");

    expect(changePassword).toHaveBeenCalledWith("OldPassw0rd!", "NewPassw0rd!");
  });

  it("goes back to the profile, which says the password is changed, when Cognito changes it", async () => {
    render(<Page />);

    await typePasswordsAndPressSave("OldPassw0rd!", "NewPassw0rd!");

    await waitFor(() =>
      expect(routerPush).toHaveBeenCalledWith("/profile?saved=password"),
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
    "says beside the field what to fix, without asking Cognito, when %s",
    async (
      _whatIsWrong,
      currentPassword,
      newPassword,
      confirmationOfNewPassword,
      fieldLabel,
      message,
    ) => {
      render(<Page />);

      await typePasswordsAndPressSave(
        currentPassword,
        newPassword,
        confirmationOfNewPassword,
      );

      // The field's description also holds its hint, so the message is looked for within it.
      expect(
        await screen.findByLabelText(fieldLabel),
      ).toHaveAccessibleDescription(expect.stringContaining(message));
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
    "says beside the field what to fix, and stays on the page, when Cognito refuses the change with %s",
    async (cognitoErrorCode, fieldLabel, message) => {
      vi.mocked(changePassword).mockRejectedValue(
        makeCognitoError(cognitoErrorCode),
      );
      render(<Page />);

      await typePasswordsAndPressSave("OldPassw0rd!", "NewPassw0rd!");

      // The field's description also holds its hint, so the message is looked for within it.
      expect(
        await screen.findByLabelText(fieldLabel),
      ).toHaveAccessibleDescription(expect.stringContaining(message));
      expect(routerPush).not.toHaveBeenCalled();
    },
  );

  it("says the changes couldn't be saved when the request never reaches Cognito", async () => {
    vi.mocked(changePassword).mockRejectedValue(new Error("Network error"));
    render(<Page />);

    await typePasswordsAndPressSave("OldPassw0rd!", "NewPassw0rd!");

    expect(
      await screen.findByText("We couldn't save your changes. Try again."),
    ).toBeVisible();
  });
});
