import { getDemoPa, expect, signIn, test } from "./fixtures";

// Reads the PAs `just seed demo` creates (engineering/docs/demo.md) and changes none of them.
test.describe("A PA's dashboard", () => {
  test("An application under review says when it was sent, with no way to withdraw it", async ({
    page,
    expectAccessible,
  }) => {
    await signIn(page, getDemoPa("sam.submitted"));

    const main = page.getByRole("main");
    await expect(main.getByRole("heading", { name: "Dashboard", level: 1 })).toBeVisible();
    await expect(main.getByText("Under review")).toBeVisible();
    await expect(main.getByText(/Sent to Kansas on/)).toBeVisible();
    await expect(main.getByText(/through Kansas' process/)).toBeVisible();
    await expect(main.getByRole("button", { name: "Withdraw application" })).toHaveCount(0);
    await expect(main.getByRole("heading", { name: "History" })).toBeVisible();
    await expect(main.getByText("You applied to Kansas to join the PA Compact.")).toBeVisible();
    await expectAccessible(page);
  });

  test("An information request shows the state's note and how to answer it", async ({
    page,
    expectAccessible,
  }) => {
    await signIn(page, getDemoPa("ira.info"));

    const main = page.getByRole("main");
    await expect(main.getByText("Information requested")).toBeVisible();
    await expect(main.getByRole("heading", { name: "Kansas' note" })).toBeVisible();
    await expect(main.getByText("Upload your NCCPA certificate.")).toBeVisible();
    await expect(main.getByText(/Kansas can withdraw it\./)).toBeVisible();
    await expect(main.getByRole("link", { name: "Update your application" })).toBeVisible();
    await expect(main.getByRole("button", { name: "Withdraw application" })).toHaveCount(0);
    await expectAccessible(page);
  });

  test("A PA asked for information a second time sees only the newest note, and answers it with a new reply", async ({
    page,
    expectAccessible,
  }) => {
    await signIn(page, getDemoPa("ari.asked-again"));
    const main = page.getByRole("main");

    await test.step("The dashboard shows the second note, and not the first", async () => {
      await expect(main.getByText("The certificate is cut off. Upload both pages.")).toBeVisible();
      await expect(main.getByText("Upload your NCCPA certificate.")).toHaveCount(0);
    });

    await test.step("The history lists both requests, and the PA's reply to the first", async () => {
      await expect(main.getByText("Kansas asked you for more information.")).toHaveCount(2);
      await expect(main.getByText("You resubmitted your application to Kansas.")).toBeVisible();
      await expectAccessible(page);
    });

    await test.step("The reply to the second request starts empty", async () => {
      await main.getByRole("link", { name: "Update your application" }).click();
      await expect(page.getByLabel(/Your reply to Kansas/)).toHaveValue("");
    });
  });

  test("A denial says how to appeal", async ({ page, expectAccessible }) => {
    await signIn(page, getDemoPa("dee.denied"));

    const main = page.getByRole("main");
    await expect(main.getByText("Not eligible", { exact: true })).toBeVisible();
    await expect(main.getByText(/You can appeal to Kansas/)).toBeVisible();
    await expectAccessible(page);
  });

  test("An application the state withdrew says when, why, and how to apply again", async ({
    page,
    expectAccessible,
  }) => {
    await signIn(page, getDemoPa("wren.withdrawn"));

    const main = page.getByRole("main");
    await expect(main.getByText(/Withdrawn on/)).toBeVisible();
    await expect(main.getByText(/so Kansas withdrew your application as incomplete\./)).toBeVisible();
    await expect(
      main.getByText("Kansas withdrew your application as incomplete after 60 days."),
    ).toBeVisible();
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
