import { getDemoStaff, expect, LOCAL_PASSWORD, type LocalUser, signIn, test } from "./fixtures";

import type { Page } from "@playwright/test";

/** Makes a staff member who signs in at the staff sign-in page with `email` and `password`. */
function makeStaffAccount(email: string, password: string): LocalUser {
  return { email, password, entry: "staff" };
}

// Two Commission administrators no other test signs in as. The first one's password is
// changed, so reset the local data before running the tests again (engineering/e2e/README.md).
const STAFF_WHO_CHANGES_PASSWORD = makeStaffAccount("casey.admin@example.org", LOCAL_PASSWORD);
const STAFF_WHO_MISTYPES_PASSWORD = makeStaffAccount("devon.admin@example.org", LOCAL_PASSWORD);

/** Opens the signed-in staff member's profile from the navigation, and waits for its heading. */
async function openProfile(page: Page) {
  await page.getByRole("link", { name: "Your profile" }).click();
  await expect(
    page.getByRole("main").getByRole("heading", { name: "Your profile", level: 1 }),
  ).toBeVisible();
}

/** Opens the signed-in staff member's password page from their profile, and fills in its three passwords. */
async function fillInPasswordChange(page: Page, currentPassword: string, newPassword: string) {
  const main = page.getByRole("main");
  await main.getByRole("link", { name: "Change Password" }).click();
  await expect(main.getByRole("heading", { name: "Change your password" })).toBeVisible();
  await main.getByLabel("Current password").fill(currentPassword);
  await main.getByLabel(/^New password/).fill(newPassword);
  await main.getByLabel("Confirm new password").fill(newPassword);
}

test.describe("A staff member's profile", () => {
  test("Staff see their name and email, and can change only their password", async ({
    page,
    expectAccessible,
  }) => {
    // Ola Oklahoma, whose profile this test does not change.
    const staff = getDemoStaff("oklahoma.staff");
    await signIn(page, staff);
    await openProfile(page);

    const main = page.getByRole("main");
    await expect(main.getByText("Ola Oklahoma")).toBeVisible();
    await expect(main.getByText(staff.email)).toBeVisible();
    await expect(
      main.getByText("To change your name or email address, contact your administrator."),
    ).toBeVisible();
    await expect(main.getByRole("link", { name: /^Change / })).toHaveText(["Change Password"]);
    await expectAccessible(page);
  });

  test("Staff change their password, and sign in with the new one", async ({
    page,
    expectAccessible,
  }) => {
    const newPassword = "Changed-Passw0rd-3";
    const main = page.getByRole("main");

    await test.step("They enter their current password and a new one", async () => {
      await signIn(page, STAFF_WHO_CHANGES_PASSWORD);
      await openProfile(page);
      await fillInPasswordChange(page, STAFF_WHO_CHANGES_PASSWORD.password, newPassword);
      await expectAccessible(page);
      await main.getByRole("button", { name: "Save" }).click();
      await expect(main.getByText("Your password is changed.")).toBeVisible();
      await expectAccessible(page);
      await page.getByRole("button", { name: "Sign out" }).click();
    });

    await test.step("They sign in with the new password", async () => {
      await signIn(page, makeStaffAccount(STAFF_WHO_CHANGES_PASSWORD.email, newPassword));
      await expect(page).not.toHaveURL(/\/login/);
    });
  });

  test("A staff member who enters a wrong current password is told it is incorrect", async ({ page, expectAccessible }) => {
    await signIn(page, STAFF_WHO_MISTYPES_PASSWORD);
    await openProfile(page);
    await fillInPasswordChange(page, "Wrong-Passw0rd-9", "Changed-Passw0rd-4");
    await page.getByRole("main").getByRole("button", { name: "Save" }).click();

    await expect(
      page.getByRole("main").getByRole("link", { name: "The current password is incorrect." }),
    ).toBeVisible();
    await expectAccessible(page);
  });
});
