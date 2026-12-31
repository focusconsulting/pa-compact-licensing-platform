import { execFileSync } from "node:child_process";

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

/** The password every user in the local Cognito shares (engineering/mocks/cognito/README.md). */
const LOCAL_PASSWORD = "Local-Passw0rd!";

/**
 * A local user, and where they sign in: PAs at `/pa/login` on the PA user pool, staff at
 * `/login` on the staff pool.
 */
export interface LocalUser {
  email: string;
  password: string;
  entry: "pa" | "staff";
}

export const SIGN_IN_PATHS = { pa: "/pa/login", staff: "/login" } as const;

/** A user with the admin role, from engineering/mocks/cognito/users.json and engineering/api/seed/users.sql. */
export const ADMIN_USER: LocalUser = {
  email: "alex.admin@example.org",
  password: LOCAL_PASSWORD,
  entry: "staff",
};

/**
 * A second admin, for a test that runs alongside one signing in as ADMIN_USER
 * and types the code itself: Cognito accepts each code only once.
 */
export const SECOND_ADMIN_USER: LocalUser = {
  email: "blair.admin@example.org",
  password: LOCAL_PASSWORD,
  entry: "staff",
};

/**
 * Returns the PA that `just seed demo` creates with the email `<name>@demo.example`, where
 * `name` is `<first name>.<surname>`.
 */
export function getDemoPa(name: string): LocalUser {
  return { email: `${name}@demo.example`, password: LOCAL_PASSWORD, entry: "pa" };
}

/**
 * Returns the state staff member that `just seed demo` creates with the email
 * `<name>@demo.example`, where `name` is `<state>.<role>`, such as `kansas.admin`.
 */
export function getDemoStaff(name: string): LocalUser {
  return { email: `${name}@demo.example`, password: LOCAL_PASSWORD, entry: "staff" };
}

/**
 * Runs the local Cognito's `totp.py` and returns what it prints. The local
 * Cognito holds each user's authenticator key, and `totp.py` is the one place
 * codes are computed (engineering/mocks/cognito/README.md).
 */
function runLocalCognitoTotpScript(...args: string[]): string {
  const command = ["compose", "-p", "pa-compact", "exec", "-T", "cognito"];
  const script = ["python3", "/opt/local-cognito/totp.py", ...args];
  return execFileSync("docker", [...command, ...script], { encoding: "utf8" }).trim();
}

/** Returns the code a local user's authenticator app shows now. */
export function getAuthenticatorCode(email: string): string {
  return runLocalCognitoTotpScript(email);
}

/** Returns the code an authenticator app shows now for a setup key, such as the one the sign-in page shows. */
function getAuthenticatorCodeForKey(setupKey: string): string {
  return runLocalCognitoTotpScript("--key", setupKey);
}

/** A code is valid for one 30-second window. */
const CODE_WINDOW_MS = 30_000;

/** Waited past the start of the next window, so it has begun on the local Cognito's clock too. */
const NEXT_WINDOW_MARGIN_MS = 1_000;

/** Extra time a test is given to sign in again: the wait for the next window, and the sign-in itself. */
const SIGN_IN_AGAIN_ALLOWANCE_MS = CODE_WINDOW_MS + 5_000;

/** Enters the email, password, and current code on the user's sign-in page, and waits to leave it or see an error. */
async function attemptSignIn(page: Page, user: LocalUser) {
  const signInPath = SIGN_IN_PATHS[user.entry];
  await page.goto(signInPath);
  await page.getByLabel("Email address").fill(user.email);
  await page.getByLabel("Password").fill(user.password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.getByLabel("6-digit code").fill(getAuthenticatorCode(user.email));
  await page.getByRole("button", { name: "Continue" }).click();
  // The attempt ends when the page leaves the sign-in page or shows an error under the code,
  // whichever comes first. The wait that loses is abandoned, and its timeout is not an error.
  const signedIn = page
    .waitForURL((url) => url.pathname !== signInPath)
    .then(() => true)
    .catch(() => false);
  const refused = page
    // A code is refused as incorrect, or as expired when another test has just used it.
    .locator("#totp-code-error")
    .waitFor()
    .then(() => false)
    .catch(() => false);
  return Promise.race([signedIn, refused]);
}

/**
 * Signs in through the user's sign-in page, answering the code it asks for, and
 * waits to leave it. Cognito accepts each code only once, so when another test has
 * just signed in as the same user in the same 30-second window, the code is
 * refused: the test is given longer, waits for the next window, and signs in
 * again.
 */
export async function signIn(page: Page, user: LocalUser) {
  if (await attemptSignIn(page, user)) return;
  test.info().setTimeout(test.info().timeout + SIGN_IN_AGAIN_ALLOWANCE_MS);
  await page.waitForTimeout(CODE_WINDOW_MS - (Date.now() % CODE_WINDOW_MS) + NEXT_WINDOW_MARGIN_MS);
  expect(await attemptSignIn(page, user), `signed in as ${user.email} with the next code`).toBe(true);
}

/** Where the local Cognito keeps the email it would have sent (engineering/mocks/cognito/README.md). */
const LOCAL_COGNITO_EMAIL_URL = `${process.env.LOCAL_COGNITO_URL ?? "http://localhost:9229"}/_aws/ses`;

/** Returns an email address for a new PA, different on every run, so that no account has it yet. */
export function generateNewPaEmail(): string {
  return `new.pa.${crypto.randomUUID()}@example.com`;
}

/** Returns every email the local Cognito recorded as sent to an address, oldest first. */
async function fetchEmailsTo(address: string): Promise<{ Body: { text_part: string } }[]> {
  const response = await fetch(LOCAL_COGNITO_EMAIL_URL);
  const { messages } = (await response.json()) as {
    messages: { Destination: { ToAddresses: string[] }; Body: { text_part: string } }[];
  };
  return messages.filter((message) => message.Destination.ToAddresses.includes(address));
}

/** Returns how many emails the local Cognito has recorded as sent to an address. */
export async function countEmailsTo(address: string): Promise<number> {
  return (await fetchEmailsTo(address)).length;
}

/**
 * Returns the 6-digit code in the newest email the local Cognito sent to an address. It waits,
 * for up to five seconds, until the address has been sent more than `sentBefore` emails, so
 * that a test asking for a second code does not read the first one.
 */
export async function getLatestEmailedCode(address: string, sentBefore = 0): Promise<string> {
  let emails = await fetchEmailsTo(address);
  for (let attempt = 0; emails.length <= sentBefore && attempt < 20; attempt += 1) {
    await new Promise((resolve) => {
      setTimeout(resolve, 250);
    });
    emails = await fetchEmailsTo(address);
  }
  const code = emails.at(-1)?.Body.text_part.match(/\b\d{6}\b/)?.[0];
  expect(code, `an emailed code for ${address}`).toBeTruthy();
  return code as string;
}

/** Returns the code an authenticator app would show now for the setup key on the page that sets up a sign-in code. */
export async function getAuthenticatorCodeOnSetupPage(page: Page): Promise<string> {
  const setupKey = (await page.getByTestId("totp-secret").innerText()).replaceAll(" ", "");
  return getAuthenticatorCodeForKey(setupKey);
}
