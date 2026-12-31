import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test as playwrightTest } from "@playwright/test";

/**
 * `test` with `expectAccessible(page)`: an axe scan for WCAG 2.1 A and AA,
 * colour contrast included, that fails the test on any violation. Every page a
 * test visits is scanned (constitution Principle V).
 */
export const test = playwrightTest.extend<{ expectAccessible: (page: Page) => Promise<void> }>({
  // Fails any test that loads a page without a Content-Security-Policy, or whose pages
  // break it. The first check keeps the second from passing against a server that sends
  // no policy, such as `next dev`.
  page: async ({ page }, use) => {
    const pagesWithoutPolicy: string[] = [];
    const policyViolations: string[] = [];
    page.on("response", (response) => {
      const request = response.request();
      const isPage = request.isNavigationRequest() && request.frame() === page.mainFrame();
      if (isPage && response.status() < 300 && !response.headers()["content-security-policy"]) {
        pagesWithoutPolicy.push(response.url());
      }
    });
    await page.exposeFunction("reportPolicyViolation", (violation: string) => {
      policyViolations.push(violation);
    });
    await page.addInitScript(() => {
      document.addEventListener("securitypolicyviolation", (event) => {
        const report = (window as unknown as { reportPolicyViolation: (violation: string) => void })
          .reportPolicyViolation;
        report(`${event.effectiveDirective} blocked ${event.blockedURI} on ${event.documentURI}`);
      });
    });

    await use(page);

    expect(pagesWithoutPolicy, "pages served without a Content-Security-Policy").toEqual([]);
    expect(policyViolations, "Content-Security-Policy violations").toEqual([]);
  },

  expectAccessible: async ({}, use) => {
    await use(async (page) => {
      const results = await new AxeBuilder({ page })
        .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
        .analyze();
      const summary = results.violations.map(
        (violation) =>
          `${violation.id}: ${violation.help} (${violation.nodes.map((node) => node.target.join(" ")).join(", ")})`,
      );
      expect(summary, `axe violations on ${page.url()}`).toEqual([]);
    });
  },
});

export { expect };

/** The password every login in the local Cognito mock uses (engineering/docs/demo.md). */
const LOCAL_PASSWORD = "Local-Passw0rd!";

/** A user with the admin role, from engineering/mocks/cognito/db/local_licensing.json and engineering/api/seed/users.sql. */
export const ADMIN_USER = {
  email: "alex.admin@example.org",
  password: LOCAL_PASSWORD,
};

/**
 * Returns the PA that `just seed demo` creates with the email `<name>@demo.example`, where
 * `name` is `<first name>.<surname>`.
 */
export function getDemoPa(name: string) {
  return { email: `${name}@demo.example`, password: LOCAL_PASSWORD };
}

/** Signs in through the sign-in page and waits to leave it. */
export async function signIn(page: Page, user: { email: string; password: string }) {
  await page.goto("/login");
  await page.getByLabel("Email address").fill(user.email);
  await page.getByLabel("Password").fill(user.password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL((url) => url.pathname !== "/login");
}
