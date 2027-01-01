import { getDemoPa, getDemoStaff, expect, signIn, test } from "./fixtures";

// Withdraws the application of Ines Incomplete and rescinds the eligibility of Remy Rescind, two
// demo PAs that `just seed demo` creates for these tests alone. Run them on a fresh seed. Retries
// are off because a retry would start from wherever the failed run left the PA.
test.describe.configure({ retries: 0 });

const RESCISSION_REASON = "The Kansas license was suspended.";

test("State staff withdraw an application whose PA didn't reply in 60 days", async ({
  page,
  expectAccessible,
}) => {
  await signIn(page, getDemoStaff("kansas.reviewer"));
  const main = page.getByRole("main");

  await test.step("The list of applications to review shows the application as incomplete", async () => {
    await page.getByRole("link", { name: "Applications to review" }).click();
    await expect(main.getByRole("row", { name: /Ines Incomplete/ })).toContainText("Incomplete");
    await expectAccessible(page);
  });

  await test.step("An application whose PA still has time to reply can't be withdrawn", async () => {
    // Ira Info's application, which this test reads and does not change.
    await main.getByRole("link", { name: "Ira Info" }).click();
    await expect(main.getByRole("heading", { name: "Ira Info", level: 1 })).toBeVisible();
    await expect(main.getByText("Upload your NCCPA certificate.")).toBeVisible();
    await expect(main.getByRole("link", { name: "Withdraw application" })).toHaveCount(0);
    await page.goBack();
  });

  await test.step("The application says what the PA didn't send, and offers to withdraw it", async () => {
    await main.getByRole("link", { name: "Ines Incomplete" }).click();
    await expect(main.getByText(/Ines Incomplete didn’t send the requested materials by/)).toBeVisible();
    await expectAccessible(page);
    await main.getByRole("link", { name: "Withdraw application" }).click();
  });

  await test.step("They confirm, and the list says the application was withdrawn", async () => {
    await expect(
      main.getByRole("heading", { name: "Withdraw Ines Incomplete's application?", level: 1 }),
    ).toBeVisible();
    await expectAccessible(page);
    await main.getByRole("button", { name: "Withdraw application" }).click();

    await expect(page).toHaveURL(/\/applications$/);
    await expect(
      main.getByRole("heading", { name: "Application withdrawn: Ines Incomplete" }),
    ).toBeVisible();
    await expect(main.getByRole("row", { name: /Ines Incomplete/ })).toHaveCount(0);
    await expectAccessible(page);
  });

  await test.step("The decided applications list now includes it", async () => {
    await main.getByRole("link", { name: "View decided applications" }).click();
    await expect(main.getByRole("row", { name: /Ines Incomplete/ })).toContainText("Withdrawn");
  });
});

test("State staff rescind a PA's eligibility, and the PA's dashboard says so", async ({
  page,
  expectAccessible,
}) => {
  const main = page.getByRole("main");

  await test.step("Staff open the record of a PA their state found eligible", async () => {
    await signIn(page, getDemoStaff("kansas.reviewer"));
    await page.getByRole("link", { name: "Applications to review" }).click();
    await main.getByRole("link", { name: "View decided applications" }).click();
    await main.getByRole("link", { name: "Remy Rescind" }).click();
    await expect(
      main.getByRole("heading", { name: "Eligible to participate in the compact" }),
    ).toBeVisible();
    await expectAccessible(page);
  });

  await test.step("Rescinding without a reason asks for one", async () => {
    await main.getByRole("link", { name: "Rescind eligibility" }).click();
    await expect(
      main.getByRole("heading", { name: "Rescind Remy Rescind's eligibility?", level: 1 }),
    ).toBeVisible();
    await main.getByRole("button", { name: "Rescind eligibility" }).click();
    await expect(
      main.getByRole("alert").getByRole("link", { name: "Enter the reason" }),
    ).toBeVisible();
    await expectAccessible(page);
  });

  await test.step("They give a reason, and the record shows it and the privilege that ended", async () => {
    await main.getByRole("textbox", { name: /Reason/ }).fill(RESCISSION_REASON);
    await main.getByRole("button", { name: "Rescind eligibility" }).click();

    await expect(main.getByRole("heading", { name: "Rescission recorded" })).toBeVisible();
    await expect(
      main.getByText(/Remy Rescind's Compact Privilege in Oklahoma was terminated/),
    ).toBeVisible();
    await expect(main.getByRole("heading", { name: "Eligibility rescinded" })).toBeVisible();
    await expect(main.getByText(`Reason: ${RESCISSION_REASON}`)).toBeVisible();
    await expect(main.getByRole("link", { name: "Rescind eligibility" })).toHaveCount(0);
    await expectAccessible(page);
  });

  await test.step("The PA's dashboard says it was rescinded and how to appeal, and not why", async () => {
    await page.getByRole("button", { name: "Sign out" }).click();
    await signIn(page, getDemoPa("remy.rescind"));
    await expect(main.getByText(/Kansas rescinded your PA Compact eligibility on/)).toBeVisible();
    await expect(main.getByText(/You can appeal to Kansas under its law/)).toBeVisible();
    await expect(main.getByText(RESCISSION_REASON)).toHaveCount(0);
    await expectAccessible(page);
  });
});
