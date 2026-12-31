import { getDemoStaff, expect, signIn, test } from "./fixtures";

// Decides the application of Rae Review, a demo PA that `just seed demo` creates for this test
// alone. Run it on a fresh seed: once Rae is found eligible, a rerun finds no application to
// review. Retries are off because a retry would start from wherever the failed run left Rae.
test.describe.configure({ retries: 0 });
test("State staff review an application, find the PA eligible, and see it on the PA's record", async ({
  page,
  expectAccessible,
}) => {
  await signIn(page, getDemoStaff("kansas.staff"));
  const main = page.getByRole("main");

  await test.step("The list of applications to review shows the application with how long it has waited", async () => {
    await page.getByRole("link", { name: "Applications to review" }).click();
    await expect(
      main.getByRole("heading", { name: "Applications to review", level: 1 }),
    ).toBeVisible();
    const row = main.getByRole("row", { name: /Rae Review/ });
    await expect(row).toContainText("Submitted");
    await expect(row).toContainText(/\d+ days?/);
    await expectAccessible(page);
  });

  await test.step("The application shows the license the PA gave beside Kansas' record of it", async () => {
    await main.getByRole("link", { name: "Rae Review" }).click();
    await expect(main.getByRole("heading", { name: "Rae Review", level: 1 })).toBeVisible();
    const licenseComparisonTable = main.getByRole("table", { name: /compared with Kansas' record/ });
    await expect(licenseComparisonTable.getByRole("row", { name: /License number/ })).toContainText(
      "Yes",
    );
    await expect(main.getByRole("heading", { name: "Your review" })).toBeVisible();
    await expectAccessible(page);
  });

  await test.step("Recording a decision with nothing filled in lists what is missing", async () => {
    await main.getByRole("button", { name: "Record decision" }).click();
    const summary = main.getByRole("alert");
    await expect(
      summary.getByRole("heading", { name: "Complete these items to record your decision:" }),
    ).toBeVisible();
    await expect(summary.getByRole("link")).toHaveText([
      "Enter the date the background check was completed.",
      "Check the box to confirm you checked the license details and the requirements.",
      "Choose Eligible or Not eligible.",
    ]);
  });

  await test.step("They enter the background check date, confirm their checks, and choose Eligible", async () => {
    const backgroundCheckDateGroup = main.getByRole("group", {
      name: /Date the background check was completed/,
    });
    await backgroundCheckDateGroup.getByRole("combobox").selectOption("01");
    await backgroundCheckDateGroup.getByRole("textbox", { name: /Day/ }).fill("5");
    await backgroundCheckDateGroup.getByRole("textbox", { name: /Year/ }).fill("2026");
    await main.getByText("I checked the license details and the requirements").click();
    await main.getByText("Eligible", { exact: true }).click();
    await main.getByRole("button", { name: "Record decision" }).click();
  });

  await test.step("They confirm, and the list says the decision was recorded", async () => {
    const dialog = page.getByRole("dialog", { name: "Record your decision" });
    await expect(dialog).toContainText(
      "Rae Review is eligible to participate in the compact, and Kansas will serve as their state of qualifying license.",
    );
    await dialog.getByRole("button", { name: "Record decision" }).click();

    await expect(page).toHaveURL(/\/applications$/);
    await expect(
      main.getByRole("heading", { name: "Decision recorded: Rae Review is eligible" }),
    ).toBeVisible();
    await expect(main.getByRole("row", { name: /Rae Review/ })).toHaveCount(0);
    await expectAccessible(page);
  });

  await test.step("The PA's record shows the decision, who made it, and what happened", async () => {
    await main.getByRole("link", { name: "View Rae Review's record" }).click();
    await expect(
      main.getByRole("heading", { name: "Eligible to participate in the compact" }),
    ).toBeVisible();
    await expect(main.getByText("Kansas is Rae Review's State of Qualifying License.")).toBeVisible();
    await expect(main.getByText(/Verified by Kim Kansas on/)).toBeVisible();
    const history = main.getByRole("table", { name: "History" });
    await expect(history.getByRole("row", { name: /Decision recorded: Eligible/ })).toContainText(
      "Kim Kansas",
    );
    await expectAccessible(page);
  });

  await test.step("The decided applications list now includes it", async () => {
    await page.getByRole("link", { name: "Applications to review" }).click();
    await main.getByRole("link", { name: "View decided applications" }).click();
    await expect(main.getByRole("row", { name: /Rae Review/ })).toContainText("Eligible");
    await expectAccessible(page);
  });
});

test("Staff of another state can't open an application sent to Kansas", async ({
  page,
  expectAccessible,
}) => {
  // This test opens the application Sam Submitted sent to Kansas, and does not change it.
  await signIn(page, getDemoStaff("kansas.staff"));
  const main = page.getByRole("main");
  await page.getByRole("link", { name: "Applications to review" }).click();
  await main.getByRole("link", { name: "Sam Submitted" }).click();
  await expect(main.getByRole("heading", { name: "Sam Submitted", level: 1 })).toBeVisible();
  const kansasApplication = page.url();
  await page.getByRole("button", { name: "Sign out" }).click();

  await signIn(page, getDemoStaff("oklahoma.staff"));
  await page.goto(kansasApplication);

  await expect(
    main.getByText("We couldn’t find this application. It may belong to another state."),
  ).toBeVisible();
  await expect(main.getByRole("heading", { name: "Sam Submitted" })).toHaveCount(0);
  await expectAccessible(page);
});
