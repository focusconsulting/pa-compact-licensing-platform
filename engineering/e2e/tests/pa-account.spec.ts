import {
  getAuthenticatorCodeForSetupPage,
  getDemoPa,
  countEmailsSentTo,
  expect,
  waitForLatestEmailedCode,
  makeNewPaEmail,
  test,
} from "./fixtures";

import type { Page } from "@playwright/test";

const CHOSEN_PASSWORD = "Chosen-Passw0rd-1";

/** Enters `email` and a password, creates the account, and waits for the page that asks for the emailed code. */
async function createAccountUpToEmailConfirmation(page: Page, email: string) {
  await page.goto("/pa/create-account");
  await page.getByLabel("Email address").fill(email);
  await page.getByLabel("Password").fill(CHOSEN_PASSWORD);
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("heading", { name: "Confirm your email address" })).toBeVisible();
}

/** Returns the page's main text with `email` replaced by `{email}`, so that pages for different addresses can be compared. */
async function getPageTextWithEmailReplaced(page: Page, email: string): Promise<string> {
  return (await page.getByRole("main").innerText()).replaceAll(email, "{email}");
}

test.describe("A PA's account", () => {
  test("A PA creates an account, confirms their email, sets up a sign-in code, and is asked to join", async ({
    page,
    expectAccessible,
  }) => {
    const email = makeNewPaEmail();

    await test.step("Choose to sign in or create an account from the home page", async () => {
      await page.goto("/");
      await page.getByRole("link", { name: "Sign in or create an account" }).click();
      await expect(page.getByRole("heading", { name: "Create an account" })).toBeVisible();
      await expectAccessible(page);
    });

    await test.step("Enter an email address and a password, and check the address", async () => {
      await page.getByLabel("Email address").fill(email);
      await page.getByLabel("Password").fill(CHOSEN_PASSWORD);
      await page.getByRole("button", { name: "Continue" }).click();
      await expect(page.getByRole("heading", { name: "Is this email address right?" })).toBeVisible();
      await expect(page.getByText(email)).toBeVisible();
      await expectAccessible(page);
      await page.getByRole("button", { name: "Create account" }).click();
    });

    await test.step("Enter a wrong code, and be told so", async () => {
      await expect(page.getByRole("heading", { name: "Confirm your email address" })).toBeVisible();
      await expectAccessible(page);
      await page.getByLabel("Code").fill("000000");
      await page.getByRole("button", { name: "Confirm" }).click();
      await expect(page.getByText("That code is incorrect.")).toBeVisible();
      await expectAccessible(page);
    });

    await test.step("Enter the code from the email", async () => {
      await page.getByLabel("Code").fill(await waitForLatestEmailedCode(email));
      await page.getByRole("button", { name: "Confirm" }).click();
    });

    await test.step("Set up a sign-in code with an authenticator app", async () => {
      await expect(page.getByRole("heading", { name: "Set up your sign-in code" })).toBeVisible();
      await expectAccessible(page);
      await page.getByLabel("6-digit code").fill(await getAuthenticatorCodeForSetupPage(page));
      await page.getByRole("button", { name: "Continue" }).click();
    });

    await test.step("See how to join, with no application yet", async () => {
      await expect(page).toHaveURL(/\/application$/);
      await expect(page.getByRole("heading", { name: "Join the PA Compact" })).toBeVisible();
      await expectAccessible(page);
    });
  });

  test("Creating an account with an email that already has one looks the same as with a new one", async ({
    page,
  }) => {
    const newEmail = makeNewPaEmail();
    const existingEmail = getDemoPa("avery.active").email;

    await createAccountUpToEmailConfirmation(page, newEmail);
    const forNewEmail = await getPageTextWithEmailReplaced(page, newEmail);
    await createAccountUpToEmailConfirmation(page, existingEmail);
    const forExistingEmail = await getPageTextWithEmailReplaced(page, existingEmail);

    expect(forExistingEmail).toBe(forNewEmail);
  });

  test("A PA who forgot their password sets a new one and signs in", async ({
    page,
    expectAccessible,
  }) => {
    const email = makeNewPaEmail();
    const newPassword = "Reset-Passw0rd-2";

    await test.step("Have an account whose email is confirmed", async () => {
      await createAccountUpToEmailConfirmation(page, email);
      await page.getByLabel("Code").fill(await waitForLatestEmailedCode(email));
      await page.getByRole("button", { name: "Confirm" }).click();
      await expect(page.getByRole("heading", { name: "Set up your sign-in code" })).toBeVisible();
    });

    await test.step("Ask for a code from the PA sign-in page", async () => {
      const sentBefore = await countEmailsSentTo(email);
      await page.goto("/pa/login");
      await page.getByRole("link", { name: "Forgot password?" }).click();
      await expect(page.getByRole("heading", { name: "Reset your password" })).toBeVisible();
      await expectAccessible(page);
      await page.getByLabel("Email address").fill(email);
      await page.getByRole("button", { name: "Send code" }).click();
      await expect(page.getByText(`If ${email} has an account, we've sent a code to it.`)).toBeVisible();
      await expectAccessible(page);

      await page.getByLabel("Code").fill(await waitForLatestEmailedCode(email, sentBefore));
      await page.getByLabel("New password", { exact: true }).fill(newPassword);
      await page.getByLabel("Confirm new password").fill(newPassword);
      await page.getByRole("button", { name: "Set password" }).click();
    });

    await test.step("Sign in with the new password", async () => {
      await expect(page).toHaveURL("/pa/login?passwordChanged=1");
      await expect(page.getByRole("heading", { name: "Password changed" })).toBeVisible();
      await expectAccessible(page);
      await page.getByLabel("Email address").fill(email);
      await page.getByLabel("Password").fill(newPassword);
      await page.getByRole("button", { name: "Sign in" }).click();
      await expect(page.getByRole("heading", { name: "Set up your sign-in code" })).toBeVisible();
    });
  });

  test("Asking to reset the password of an email with no account looks the same as for one with an account", async ({
    page,
  }) => {
    const withAccount = getDemoPa("sam.submitted").email;
    const withoutAccount = makeNewPaEmail();

    // Asks to reset the password of `email`, and returns the text of the page that follows.
    const getResetPageTextFor = async (email: string) => {
      await page.goto("/forgot-password?entry=pa");
      await page.getByLabel("Email address").fill(email);
      await page.getByRole("button", { name: "Send code" }).click();
      await expect(page.getByRole("heading", { name: "Set a new password" })).toBeVisible();
      return getPageTextWithEmailReplaced(page, email);
    };

    expect(await getResetPageTextFor(withoutAccount)).toBe(await getResetPageTextFor(withAccount));
  });
});
