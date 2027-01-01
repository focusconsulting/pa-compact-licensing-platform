import { getDemoPa, expect, signIn, test } from "./fixtures";

test.describe("Signing out a PA who stops using the site", () => {
  test.beforeEach(async ({ page }) => {
    // The page's clock runs as usual until a test moves it on.
    await page.clock.install();
  });

  test("After nine and a half idle minutes, the PA is asked if they are still there", async ({
    page,
    expectAccessible,
  }) => {
    await signIn(page, getDemoPa("wren.withdrawn"));

    await page.clock.fastForward("09:30");

    await expect(page.getByRole("heading", { name: "Are you still there?" })).toBeVisible();
    await expectAccessible(page);
  });

  test("Choosing to stay signed in keeps the PA on their page", async ({ page }) => {
    await signIn(page, getDemoPa("ira.info"));
    const url = page.url();
    await page.clock.fastForward("09:30");

    await page.getByRole("button", { name: "Stay signed in" }).click();
    await page.clock.fastForward("09:00");

    await expect(page.getByRole("heading", { name: "Are you still there?" })).toBeHidden();
    expect(page.url()).toBe(url);
  });

  test("After ten idle minutes, the PA is signed out and told why", async ({
    page,
    expectAccessible,
  }) => {
    await signIn(page, getDemoPa("pia.expired"));

    await page.clock.fastForward("10:00");

    await expect(page).toHaveURL("/pa/login?signedOut=idle");
    await expect(
      page.getByText("For your security, we signed you out. Sign in to continue."),
    ).toBeVisible();
    await expectAccessible(page);
  });
});
