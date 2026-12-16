import { expect, LOCAL_PASSWORD, type LocalUser, signIn, test } from "./fixtures";

import type { Page } from "@playwright/test";

/** A staff member who signs in at the staff sign-in page with `email` and `password`. */
function staffAccount(email: string, password: string): LocalUser {
  return { email, password, entry: "staff" };
}

// Two Commission administrators no other test signs in as. The first one's password is
// changed, so reset the local data before running the tests again (README.md).
const STAFF_WHO_CHANGES_PASSWORD = staffAccount("casey.admin@example.org", LOCAL_PASSWORD);
const STAFF_WHO_MISTYPES_PASSWORD = staffAccount("devon.admin@example.org", LOCAL_PASSWORD);

/** Opens the signed-in staff member's password page from their profile, and fills in its three passwords. */
async function fillInPasswordChange(page: Page, current: string, newPassword: string) {
  const main = page.getByRole("main");
  await main.getByRole("link", { name: "Change Password" }).click();
  await expect(main.getByRole("heading", { name: "Change your password" })).toBeVisible();
  await main.getByLabel("Current password").fill(current);
  await main.getByLabel(/^New password/).fill(newPassword);
  await main.getByLabel("Confirm new password").fill(newPassword);
}

test.describe("A staff member's profile", () => {
  test("Staff see their profile, and change their password", async ({ page, expectAccessible }) => {
    const newPassword = "Changed-Passw0rd-3";
    const main = page.getByRole("main");

    await test.step("Their profile shows their name and email, which only an administrator changes", async () => {
      await signIn(page, STAFF_WHO_CHANGES_PASSWORD);
      await page.getByRole("link", { name: "Your profile" }).click();
      await expect(main.getByRole("heading", { name: "Your profile", level: 1 })).toBeVisible();
      await expect(main.getByText("Casey Admin")).toBeVisible();
      await expect(main.getByText(STAFF_WHO_CHANGES_PASSWORD.email)).toBeVisible();
      await expect(
        main.getByText("To change your name or email address, contact your administrator."),
      ).toBeVisible();
      await expect(main.getByRole("link", { name: /^Change / })).toHaveText(["Change Password"]);
      await expectAccessible(page);
    });

    await test.step("They change their password", async () => {
      await fillInPasswordChange(page, STAFF_WHO_CHANGES_PASSWORD.password, newPassword);
      await expectAccessible(page);
      await main.getByRole("button", { name: "Save" }).click();
      await expect(main.getByText("Your password is changed.")).toBeVisible();
      await expectAccessible(page);
      await page.getByRole("button", { name: "Sign out" }).click();
    });

    await test.step("They sign in with the new password", async () => {
      await signIn(page, staffAccount(STAFF_WHO_CHANGES_PASSWORD.email, newPassword));
      await expect(page).not.toHaveURL(/\/login/);
    });
  });

  test("A wrong current password is refused", async ({ page, expectAccessible }) => {
    await signIn(page, STAFF_WHO_MISTYPES_PASSWORD);
    await page.getByRole("link", { name: "Your profile" }).click();
    await fillInPasswordChange(page, "Wrong-Passw0rd-9", "Changed-Passw0rd-4");
    await page.getByRole("main").getByRole("button", { name: "Save" }).click();

    await expect(
      page.getByRole("main").getByRole("link", { name: "The current password is incorrect." }),
    ).toBeVisible();
    await expectAccessible(page);
  });
});
