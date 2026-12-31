import { ADMIN_USER, getDemoPa, expect, test } from "./fixtures";

test.describe("Signing in on the sign-in page for the other kind of user", () => {
  test("A staff member who signs in on the PA sign-in page is told the email address or password is incorrect", async ({
    page,
    expectAccessible,
  }) => {
    await page.goto("/pa/login");
    await page.getByLabel("Email address").fill(ADMIN_USER.email);
    await page.getByLabel("Password").fill(ADMIN_USER.password);
    await page.getByRole("button", { name: "Sign in" }).click();

    await expect(page.getByText("The email address or password is incorrect.")).toBeVisible();
    await expectAccessible(page);
  });

  test("A PA who signs in on the staff sign-in page is told the email address or password is incorrect", async ({
    page,
  }) => {
    const pa = getDemoPa("dee.denied");

    await page.goto("/login");
    await page.getByLabel("Email address").fill(pa.email);
    await page.getByLabel("Password").fill(pa.password);
    await page.getByRole("button", { name: "Sign in" }).click();

    await expect(page.getByText("The email address or password is incorrect.")).toBeVisible();
  });
});
