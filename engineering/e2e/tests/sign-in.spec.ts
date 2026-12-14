import {
  ADMIN_USER,
  authenticatorCode,
  authenticatorCodeForKey,
  expect,
  SECOND_ADMIN_USER,
  signIn,
  test,
} from "./fixtures";

/** A staff member an administrator has invited, with the temporary password from their invitation (engineering/mocks/cognito/README.md). */
const INVITED_USER = { email: "backfill@example.com", temporaryPassword: "Temp-Passw0rd!" };

test.describe("Signing in", () => {
  test("A registered user signs in and sees their account on the dashboard", async ({
    page,
    expectAccessible,
  }) => {
    await test.step("Open the sign-in page", async () => {
      await page.goto("/login");
      await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
      await expectAccessible(page);
    });

    await test.step("Sign in with their email and password", async () => {
      await page.getByLabel("Email address").fill(ADMIN_USER.email);
      await page.getByLabel("Password").fill(ADMIN_USER.password);
      await page.getByRole("button", { name: "Sign in" }).click();
    });

    await test.step("Enter the code from their authenticator app", async () => {
      await expect(page.getByRole("heading", { name: "Enter your authentication code" })).toBeVisible();
      await expectAccessible(page);
      await page.getByLabel("Authentication code").fill(authenticatorCode(ADMIN_USER.email));
      await page.getByRole("button", { name: "Continue" }).click();
    });

    await test.step("See their name, email, and role on the dashboard", async () => {
      await expect(page).toHaveURL("/dashboard");
      const dashboard = page.getByRole("main");
      await expect(dashboard.getByRole("heading", { name: "Dashboard" })).toBeVisible();
      await expect(dashboard.getByText(ADMIN_USER.email)).toBeVisible();
      await expect(dashboard.getByText("Alex Admin")).toBeVisible();
      await expect(dashboard.getByRole("cell", { name: "admin", exact: true })).toBeVisible();
      await expect(page.getByRole("banner").getByText("Alex Admin")).toBeVisible();
      await expectAccessible(page);
    });
  });

  test("A visitor reaches sign-in from the home page", async ({ page, expectAccessible }) => {
    await page.goto("/");
    await expect(page.getByRole("heading", { name: "PA Compact", level: 1 })).toBeVisible();
    await expectAccessible(page);

    await page.getByRole("link", { name: "Sign in as staff" }).click();

    await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  });

  test("A signed-in user's own card on the home page leads to their dashboard", async ({
    page,
    expectAccessible,
  }) => {
    await signIn(page, SECOND_ADMIN_USER);
    await page.getByRole("link", { name: "PA Compact" }).first().click();

    const dashboardLink = page.getByRole("link", { name: "Go to your dashboard" });
    await expect(dashboardLink).toBeVisible();
    await expectAccessible(page);
    await dashboardLink.click();

    await expect(page).toHaveURL("/dashboard");
  });

  test("A wrong password is refused with a message, and the user stays on the sign-in page", async ({
    page,
    expectAccessible,
  }) => {
    await page.goto("/login");
    await page.getByLabel("Email address").fill(ADMIN_USER.email);
    await page.getByLabel("Password").fill("Not-the-passw0rd");
    await page.getByRole("button", { name: "Sign in" }).click();

    // The message is the identity provider's own wording.
    await expect(page.getByRole("heading", { name: "Error" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
    await expectAccessible(page);
  });

  test("A wrong authentication code is refused, and the user can start over", async ({
    page,
    expectAccessible,
  }) => {
    await test.step("Sign in with their email and password", async () => {
      await page.goto("/login");
      await page.getByLabel("Email address").fill(ADMIN_USER.email);
      await page.getByLabel("Password").fill(ADMIN_USER.password);
      await page.getByRole("button", { name: "Sign in" }).click();
    });

    await test.step("Enter a code their authenticator app did not show", async () => {
      await page.getByLabel("Authentication code").fill("000000");
      await page.getByRole("button", { name: "Continue" }).click();
      await expect(page.getByRole("heading", { name: "Error" })).toBeVisible();
      await expect(page.getByRole("heading", { name: "Enter your authentication code" })).toBeVisible();
      await expectAccessible(page);
    });

    await test.step("Start over and see the sign-in form again", async () => {
      await page.getByRole("button", { name: "Start over" }).click();
      await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
    });
  });

  test("A staff member invited by an administrator sets a password and an authenticator app, then sees their dashboard", async ({
    page,
    expectAccessible,
  }) => {
    await test.step("Sign in with the temporary password from their invitation", async () => {
      await page.goto("/login");
      await page.getByLabel("Email address").fill(INVITED_USER.email);
      await page.getByLabel("Password").fill(INVITED_USER.temporaryPassword);
      await page.getByRole("button", { name: "Sign in" }).click();
    });

    await test.step("Choose a new password", async () => {
      await expect(page.getByRole("heading", { name: "Set a new password" })).toBeVisible();
      await expectAccessible(page);
      await page.getByLabel("New password", { exact: true }).fill("Chosen-Passw0rd-2");
      await page.getByLabel("Confirm new password").fill("Chosen-Passw0rd-2");
      await page.getByRole("button", { name: "Set password" }).click();
    });

    await test.step("Add the setup key to their authenticator app and enter the code it shows", async () => {
      await expect(page.getByRole("heading", { name: "Set up your authenticator app" })).toBeVisible();
      await expectAccessible(page);
      const setupKey = (await page.getByTestId("totp-secret").innerText()).replaceAll(" ", "");
      await page.getByLabel("Authentication code").fill(authenticatorCodeForKey(setupKey));
      await page.getByRole("button", { name: "Continue" }).click();
    });

    await test.step("See their dashboard", async () => {
      await expect(page).toHaveURL("/dashboard");
      await expect(page.getByRole("main").getByText(INVITED_USER.email)).toBeVisible();
      await expectAccessible(page);
    });
  });
});
