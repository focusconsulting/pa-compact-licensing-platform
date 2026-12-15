import { ADMIN_USER, demoStaff, expect, signIn, test } from "./fixtures";

// Making a state live can't be undone, so this uses Vermont, which no other spec or the demo
// seed touches. Run it again locally only after a fresh seed (README).
test.describe("Setting up the compact and a state", () => {
  test("The Commission adds a member state and makes it live", async ({
    page,
    expectAccessible,
  }) => {
    await signIn(page, ADMIN_USER);

    await test.step("Open the PA Compact settings", async () => {
      await page.getByRole("link", { name: "Settings" }).click();
      await expect(page.getByRole("heading", { name: "PA Compact settings" })).toBeVisible();
      await expectAccessible(page);
    });

    await test.step("Add Vermont as a member from March 1, 2026, able to be a state of qualifying license", async () => {
      await page.getByLabel("Add a member state").selectOption("VT");
      await page.getByRole("button", { name: "Add", exact: true }).click();
      await expect(page.getByRole("heading", { name: "Vermont settings" })).toBeVisible();
      const since = page.getByRole("group", { name: "Member since" });
      await since.getByRole("combobox").selectOption("03");
      await since.getByRole("textbox").first().fill("1");
      await since.getByRole("textbox").last().fill("2026");
      // A state goes live only once it can be a state of qualifying license. USWDS moves the
      // checkbox off-screen behind its own box, so click the label, as a person would. The
      // label's text goes on to give the hint, so it is matched by how it starts.
      await page.getByText(/^Vermont can be a state of qualifying license/).click();
      await expect(
        page.getByRole("checkbox", { name: /^Vermont can be a state of qualifying license/ }),
      ).toBeChecked();
      await page.getByLabel(/^Fee for a Compact Privilege in Vermont/).fill("75.00");
      await page.getByRole("button", { name: "Save changes" }).click();
      await expect(page.getByText("Your changes are saved.")).toBeVisible();
      await expectAccessible(page);
    });

    await test.step("Make Vermont live, after confirming it can't be undone", async () => {
      await page.getByRole("link", { name: "Settings" }).click();
      await page.getByRole("button", { name: "Make Vermont live" }).click();
      const confirm = page.getByRole("dialog", { name: "Make Vermont live?" });
      await expect(
        confirm.getByText("PAs will be able to pick Vermont. You can't undo this."),
      ).toBeVisible();
      // Scan once the dialog has finished fading in, or its text reads as low contrast.
      await expect(page.locator(".usa-modal-wrapper.is-visible")).toHaveCSS("opacity", "1");
      await expectAccessible(page);
      await confirm.getByRole("button", { name: "Make Vermont live" }).click();
      await expect(page.getByText("Vermont is live.")).toBeVisible();
      await expect(page.getByRole("button", { name: "Make Vermont live" })).toHaveCount(0);
    });
  });

  test("A state's administrator saves the state's settings, fixing a link first", async ({
    page,
    expectAccessible,
  }) => {
    await signIn(page, demoStaff("kansas.admin"));

    await test.step("Open Kansas' settings", async () => {
      await page.getByRole("link", { name: "Settings" }).click();
      await expect(page.getByRole("heading", { name: "Kansas settings" })).toBeVisible();
      await expect(page.getByText("Only the Commission can change these.")).toBeVisible();
      await expectAccessible(page);
    });

    await test.step("Be told to fix a link that isn't https", async () => {
      await page.getByLabel("Link to Kansas' practice requirements").fill("http://ks.example");
      await page.getByRole("button", { name: "Save changes" }).click();
      await expect(
        page.getByRole("link", { name: "Enter a link that starts with https://." }),
      ).toBeVisible();
      await expectAccessible(page);
    });

    await test.step("Fix it, change what a PA must provide, and save", async () => {
      await page.getByLabel("Link to Kansas' practice requirements").fill("https://ks.example/pa");
      // USWDS hides the radio input behind its own circle, so click the label, as a person would.
      const jurisprudence = page.getByRole("group", { name: "Jurisprudence requirement" });
      await jurisprudence.getByText("A document upload").click();
      await expect(jurisprudence.getByLabel("A document upload")).toBeChecked();
      await page.getByRole("button", { name: "Save changes" }).click();
      await expect(page.getByText("Your changes are saved.")).toBeVisible();
    });

    await test.step("See every member state's contact", async () => {
      await page.getByRole("link", { name: "State contacts" }).click();
      await expect(page.getByRole("heading", { name: "State contacts" })).toBeVisible();
      await expect(page.getByRole("cell", { name: "Kansas Licensing" })).toBeVisible();
      await expectAccessible(page);
    });
  });
});
