import { getDemoPa, expect, signIn, test } from "./fixtures";

// Reads the PAs `just seed demo` creates (engineering/docs/demo.md) and changes none of them.
test.describe("A PA's dashboard", () => {
  test("An application under review says when it was sent, and offers to withdraw it", async ({
    page,
    expectAccessible,
  }) => {
    await signIn(page, getDemoPa("sam.submitted"));

    const main = page.getByRole("main");
    await expect(main.getByRole("heading", { name: "Dashboard", level: 1 })).toBeVisible();
    await expect(main.getByText("Under review")).toBeVisible();
    await expect(main.getByText(/Sent to Kansas on/)).toBeVisible();
    await expect(main.getByText(/through Kansas' process/)).toBeVisible();
    await expect(main.getByRole("button", { name: "Withdraw application" })).toBeVisible();
    await expectAccessible(page);
  });

  test("A denial says how to appeal", async ({ page, expectAccessible }) => {
    await signIn(page, getDemoPa("dee.denied"));

    const main = page.getByRole("main");
    await expect(main.getByText("Not eligible", { exact: true })).toBeVisible();
    await expect(main.getByText(/You can appeal to Kansas/)).toBeVisible();
    await expectAccessible(page);
  });

  test("A withdrawn application says when it was withdrawn", async ({ page, expectAccessible }) => {
    await signIn(page, getDemoPa("wren.withdrawn"));

    const main = page.getByRole("main");
    await expect(main.getByText(/Withdrawn on/)).toBeVisible();
    await expectAccessible(page);
  });

  test("An eligible PA sees their license, when Kansas verified it, and their privileges", async ({
    page,
    expectAccessible,
  }) => {
    await signIn(page, getDemoPa("avery.active"));

    const main = page.getByRole("main");
    await expect(main.getByRole("heading", { name: "Your qualifying license" })).toBeVisible();
    await expect(main.getByText(/Verified by Kansas/)).toBeVisible();
    await expect(main.getByRole("heading", { name: "Your Compact Privileges" })).toBeVisible();
    await expectAccessible(page);
  });

  test("A PA who is barred from applying is told they can't apply yet, and stays on the dashboard", async ({
    page,
    expectAccessible,
  }) => {
    await signIn(page, getDemoPa("bea.barred-until"));

    await expect(page.getByText(/You can't apply to join the PA Compact yet/)).toBeVisible();
    await expect(page).toHaveURL("/dashboard");
    await expectAccessible(page);
  });

  test("A PA with a draft application is sent to it on signing in", async ({ page }) => {
    await signIn(page, getDemoPa("dana.draft"));

    await expect(page).toHaveURL(/\/application$/);
  });
});
