import {
  getAuthenticatorCodeForKey,
  getDemoPa,
  getDemoStaff,
  expect,
  waitForLatestCodeEmailedByApi,
  waitForLatestEmailedCode,
  type LocalUser,
  makeNewPaEmail,
  readAuthenticatorSetupKey,
  signIn,
  test,
} from "./fixtures";

import type { Page } from "@playwright/test";

const CHOSEN_PASSWORD = "Chosen-Passw0rd-1";

/** Makes a PA who signs in with `email` and `password`, and with codes from an authenticator app set up with `authenticatorKey`. */
function makePaAccount(email: string, password: string, authenticatorKey?: string): LocalUser {
  return { email, password, entry: "pa", authenticatorKey };
}

/**
 * Creates a PA account with a new email, confirms it, and sets up an authenticator app,
 * and returns the PA. A test that changes a PA's email or password uses one of these,
 * so the demo PAs other tests sign in as keep theirs.
 */
async function createPaAccount(page: Page): Promise<LocalUser> {
  const email = makeNewPaEmail();
  await page.goto("/pa/create-account");
  await page.getByLabel("Email address").fill(email);
  await page.getByLabel("Password").fill(CHOSEN_PASSWORD);
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByRole("button", { name: "Create account" }).click();
  await page.getByLabel("Code").fill(await waitForLatestEmailedCode(email));
  await page.getByRole("button", { name: "Confirm" }).click();
  await expect(page.getByRole("heading", { name: "Set up your sign-in code" })).toBeVisible();
  const authenticatorKey = await readAuthenticatorSetupKey(page);
  await page.getByLabel("6-digit code").fill(getAuthenticatorCodeForKey(authenticatorKey));
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page).toHaveURL(/\/application$/);
  return makePaAccount(email, CHOSEN_PASSWORD, authenticatorKey);
}

/** Opens the signed-in PA's profile from the navigation, and waits for its heading. */
async function openProfile(page: Page) {
  await page.getByRole("link", { name: "Your profile" }).click();
  await expect(page.getByRole("heading", { name: "Your profile", level: 1 })).toBeVisible();
}

/** Asks to change the signed-in PA's email to `newEmail`, from their profile, and waits for the code page. */
async function askToChangeEmail(page: Page, newEmail: string) {
  await openProfile(page);
  await page.getByRole("link", { name: "Change Email address" }).click();
  await page.getByLabel("New email address").fill(newEmail);
  await page.getByRole("button", { name: "Send code" }).click();
  await expect(page.getByText(`We've emailed a 6-digit code to ${newEmail}.`)).toBeVisible();
}

test.describe("A PA's profile", () => {
  test("A PA changes their address, and Kansas sees the change on the PA's record", async ({
    page,
    expectAccessible,
  }) => {
    // Avery Active, whom Kansas found eligible. A different second line on each run makes
    // each run a change.
    const secondLine = `Unit ${Date.now()}`;
    const main = page.getByRole("main");

    await test.step("The PA changes their address from their profile", async () => {
      await signIn(page, getDemoPa("avery.active"));
      await openProfile(page);
      await main.getByRole("link", { name: "Change Primary residence address" }).click();
      await expect(
        main.getByRole("heading", { name: "Change your primary residence address" }),
      ).toBeVisible();
      await expectAccessible(page);
      await main.getByLabel(/^Street address(?! line 2)/).fill("200 Moved Avenue");
      await main.getByLabel("Street address line 2").fill(secondLine);
      await main.getByLabel("City").fill("Topeka");
      await main.getByLabel("State").selectOption("KS");
      await main.getByLabel("ZIP code").fill("66603");
      await main.getByRole("button", { name: "Save" }).click();
    });

    await test.step("Their profile says the address is saved, and shows it", async () => {
      await expect(page).toHaveURL(/\/profile\?saved=address$/);
      await expect(main.getByText("Your address is saved.")).toBeVisible();
      await expect(main.getByText(`200 Moved Avenue${secondLine}Topeka, KS 66603`)).toBeVisible();
      await expectAccessible(page);
      await page.getByRole("button", { name: "Sign out" }).click();
    });

    await test.step("Kansas staff see the new address, changed since Kansas verified it, and the change in the history", async () => {
      await signIn(page, getDemoStaff("kansas.staff"));
      await page.getByRole("link", { name: "Applications to review" }).click();
      await main.getByRole("link", { name: "View decided applications" }).click();
      await main.getByRole("link", { name: "Avery Active" }).click();
      await expect(main.getByRole("heading", { name: "Avery Active", level: 1 })).toBeVisible();
      const residence = main.getByRole("row", { name: /Primary residence address/ });
      await expect(residence).toContainText(`200 Moved Avenue, ${secondLine}, Topeka, KS, 66603`);
      await expect(residence).toContainText(
        /Entered by Avery Active\. Changed on .+, after Kansas verified it on /,
      );
      const history = main.getByRole("table", { name: "History" });
      await expect(history.getByRole("row", { name: /Address changed/ }).first()).toContainText(
        "Avery Active",
      );
      await expectAccessible(page);
    });
  });

  test("A PA whose details Kansas verified can change only their email, password, address, and telephone", async ({
    page,
    expectAccessible,
  }) => {
    // Enzo Encumbered, whom Kansas found eligible, and whom this test does not change.
    await signIn(page, getDemoPa("enzo.encumbered"));
    await openProfile(page);

    const main = page.getByRole("main");
    await expect(main.getByRole("heading", { name: /^Verified by Kansas on/ })).toBeVisible();
    await expect(main.getByText("Enzo Encumbered", { exact: true })).toBeVisible();
    await expect(main.getByRole("link", { name: /^Change / })).toHaveText([
      "Change Email address",
      "Change Password",
      "Change Primary residence address",
      "Change Telephone",
    ]);
    await expectAccessible(page);
  });

  test("A PA changes their email address with the emailed code, and signs in with it", async ({
    page,
    expectAccessible,
  }) => {
    const pa = await createPaAccount(page);
    const newEmail = makeNewPaEmail();
    const main = page.getByRole("main");

    await test.step("The PA asks for a code at their new address", async () => {
      await askToChangeEmail(page, newEmail);
      await expect(
        main.getByRole("heading", { name: "Confirm your new email address" }),
      ).toBeVisible();
      await expectAccessible(page);
    });

    await test.step("They enter the code, and their profile shows the new address", async () => {
      await main.getByLabel("Enter your 6-digit code").fill(await waitForLatestCodeEmailedByApi(newEmail));
      await main.getByRole("button", { name: "Confirm" }).click();
      await expect(
        main.getByText("Your email address is changed. Use it the next time you sign in."),
      ).toBeVisible();
      await expect(main.getByText(newEmail)).toBeVisible();
      await expectAccessible(page);
      await page.getByRole("button", { name: "Sign out" }).click();
    });

    await test.step("They sign in with the new address", async () => {
      await signIn(page, makePaAccount(newEmail, pa.password, pa.authenticatorKey));
      await openProfile(page);
      await expect(main.getByText(newEmail)).toBeVisible();
    });
  });

  test("A PA who enters a wrong code for their new email address is told the code is incorrect or has expired", async ({
    page,
    expectAccessible,
  }) => {
    await createPaAccount(page);
    const newEmail = makeNewPaEmail();
    await askToChangeEmail(page, newEmail);

    const main = page.getByRole("main");
    await main.getByLabel("Enter your 6-digit code").fill("000000");
    await main.getByRole("button", { name: "Confirm" }).click();
    await expect(
      main.getByRole("link", {
        name: `That code is incorrect or has expired. Check the email we sent to ${newEmail}. If it says the address already has an account, use a different email address.`,
      }),
    ).toBeVisible();
    await expectAccessible(page);
  });

  test("A PA changes their password, and signs in with the new one", async ({
    page,
    expectAccessible,
  }) => {
    const pa = await createPaAccount(page);
    const newPassword = "Changed-Passw0rd-2";
    const main = page.getByRole("main");

    await test.step("The PA enters their current password and a new one", async () => {
      await openProfile(page);
      await main.getByRole("link", { name: "Change Password" }).click();
      await expect(main.getByRole("heading", { name: "Change your password" })).toBeVisible();
      await expectAccessible(page);
      await main.getByLabel("Current password").fill(pa.password);
      await main.getByLabel(/^New password/).fill(newPassword);
      await main.getByLabel("Confirm new password").fill(newPassword);
      await main.getByRole("button", { name: "Save" }).click();
      await expect(main.getByText("Your password is changed.")).toBeVisible();
      await expectAccessible(page);
      await page.getByRole("button", { name: "Sign out" }).click();
    });

    await test.step("They sign in with the new password", async () => {
      await signIn(page, makePaAccount(pa.email, newPassword, pa.authenticatorKey));
      await expect(page).not.toHaveURL(/\/login/);
    });
  });
});
