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

/** The password every user in the Cognito mock shares (engineering/mocks/cognito/README.md). */
export const LOCAL_PASSWORD = "Local-Passw0rd!";

/**
 * A user of the local system. `entry` says which of the two sign-in pages they use: PAs sign in
 * at `/pa/login` and staff at `/login`, because Cognito keeps the two groups in separate user pools.
 */
export interface LocalUser {
  email: string;
  password: string;
  entry: "pa" | "staff";
  /** The key of an authenticator app the test set up itself, for a user the Cognito mock holds no key for. */
  authenticatorKey?: string;
}

/** The address of the sign-in page for PAs and of the one for staff. */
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
 * `<name>@demo.example`, where `name` is `<state>.<role>`.
 */
export function getDemoStaff(name: string): LocalUser {
  return { email: `${name}@demo.example`, password: LOCAL_PASSWORD, entry: "staff" };
}

/**
 * Runs the Cognito mock's `totp.py` with `args` and returns what it prints. The Cognito mock
 * holds each user's authenticator key, and `totp.py` is the one place codes are computed
 * (engineering/mocks/cognito/README.md).
 */
function runCognitoMockTotpScript(...args: string[]): string {
  const command = ["compose", "-p", "pa-compact", "exec", "-T", "cognito"];
  const script = ["python3", "/opt/local-cognito/totp.py", ...args];
  return execFileSync("docker", [...command, ...script], { encoding: "utf8" }).trim();
}

/** Returns the code the authenticator app of the user with `email` shows now. */
export function getAuthenticatorCode(email: string): string {
  return runCognitoMockTotpScript(email);
}

/** Returns the code an authenticator app shows now for `setupKey`, such as the key the sign-in page shows. */
export function getAuthenticatorCodeForKey(setupKey: string): string {
  return runCognitoMockTotpScript("--key", setupKey);
}

/** A code is valid for one 30-second window. */
const CODE_WINDOW_MS = 30_000;

/** How long to wait past the start of the next window, so that it has begun on the Cognito mock's clock too. */
const NEXT_WINDOW_MARGIN_MS = 1_000;

/** Extra time a test is given to sign in again: the wait for the next window, and the sign-in itself. */
const SIGN_IN_AGAIN_ALLOWANCE_MS = CODE_WINDOW_MS + 5_000;

/**
 * Enters the email, password, and current code on the user's sign-in page, and waits to leave it
 * or see an error. Returns whether the user was signed in.
 */
async function attemptSignIn(page: Page, user: LocalUser) {
  const signInPath = SIGN_IN_PATHS[user.entry];
  await page.goto(signInPath);
  await page.getByLabel("Email address").fill(user.email);
  await page.getByLabel("Password").fill(user.password);
  await page.getByRole("button", { name: "Sign in" }).click();
  const code = user.authenticatorKey
    ? getAuthenticatorCodeForKey(user.authenticatorKey)
    : getAuthenticatorCode(user.email);
  await page.getByLabel("6-digit code").fill(code);
  await page.getByRole("button", { name: "Continue" }).click();
  // Whichever comes first; the other wait is abandoned, and its timeout is not an error.
  const signedIn = page
    .waitForURL((url) => url.pathname !== signInPath)
    .then(() => true)
    .catch(() => false);
  // False whether the error appears or the wait for it times out: either way the sign-in did not succeed.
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

const COGNITO_MOCK_URL = process.env.LOCAL_COGNITO_URL ?? "http://localhost:9229";

/** Where the Cognito mock keeps the email it would have sent (engineering/mocks/cognito/README.md). */
const COGNITO_MOCK_EMAIL_URL = `${COGNITO_MOCK_URL}/_aws/ses`;

/** Makes an email address for a new PA, different on every run, so that no account has it yet. */
export function makeNewPaEmail(): string {
  return `new.pa.${crypto.randomUUID()}@example.com`;
}

/** Returns the text of each email the Cognito mock sent to `address`, oldest first. */
async function fetchEmailsSentByCognitoMock(address: string): Promise<string[]> {
  const response = await fetch(COGNITO_MOCK_EMAIL_URL);
  const { messages } = (await response.json()) as {
    messages: { Destination: { ToAddresses: string[] }; Body: { text_part: string } }[];
  };
  return messages
    .filter((message) => message.Destination.ToAddresses.includes(address))
    .map((message) => message.Body.text_part);
}

/** Where maildev, which receives the email the API sends locally, lists it. */
const MAILDEV_EMAIL_URL = `${process.env.MAILDEV_URL ?? "http://localhost:1080"}/email`;

/** Returns the text of each email the API sent to `address`, oldest first. */
async function fetchEmailsSentByApi(address: string): Promise<string[]> {
  const response = await fetch(MAILDEV_EMAIL_URL);
  const emails = (await response.json()) as { to: { address: string }[]; text: string }[];
  return emails
    .filter((email) => email.to.some((recipient) => recipient.address === address))
    .map((email) => email.text);
}

/** Returns how many emails the Cognito mock has sent to `address`. */
export async function countEmailsSentTo(address: string): Promise<number> {
  return (await fetchEmailsSentByCognitoMock(address)).length;
}

/** How many times the list of emails is read again while waiting for a new one. */
const EMAIL_CHECK_ATTEMPTS = 20;

/** The wait between two reads of the list: with 20 attempts, a new email is waited for up to 5 seconds. */
const EMAIL_CHECK_INTERVAL_MS = 250;

/**
 * Returns the 6-digit code in the newest of the emails `fetchEmailsSentTo` lists for `address`,
 * once there are more than `sentBefore` of them. The email is sent a moment after the page asks
 * for it, so the list is read again for up to 5 seconds.
 */
async function waitForLatestCodeIn(
  fetchEmailsSentTo: (address: string) => Promise<string[]>,
  address: string,
  sentBefore: number,
): Promise<string> {
  let emails = await fetchEmailsSentTo(address);
  for (let attempt = 0; emails.length <= sentBefore && attempt < EMAIL_CHECK_ATTEMPTS; attempt += 1) {
    await new Promise((resolve) => {
      setTimeout(resolve, EMAIL_CHECK_INTERVAL_MS);
    });
    emails = await fetchEmailsSentTo(address);
  }
  const code = emails.at(-1)?.match(/\b\d{6}\b/)?.[0];
  expect(code, `an emailed code for ${address}`).toBeTruthy();
  return code as string;
}

/**
 * Waits up to 5 seconds for the Cognito mock to have sent `address` more than `sentBefore`
 * emails, and returns the 6-digit code in the newest.
 */
export async function waitForLatestEmailedCode(address: string, sentBefore = 0): Promise<string> {
  return waitForLatestCodeIn(fetchEmailsSentByCognitoMock, address, sentBefore);
}

/**
 * Waits up to 5 seconds for the API to have sent `address` more than `sentBefore` emails, and
 * returns the 6-digit code in the newest, such as the code that confirms a new email address.
 */
export async function waitForLatestCodeEmailedByApi(address: string, sentBefore = 0): Promise<string> {
  return waitForLatestCodeIn(fetchEmailsSentByApi, address, sentBefore);
}

/** Returns the key shown on the sign-in code setup page, which a person adds to their authenticator app. */
export async function readAuthenticatorSetupKey(page: Page): Promise<string> {
  return (await page.getByTestId("totp-secret").innerText()).replaceAll(" ", "");
}

/**
 * Reads the setup key shown on the sign-in code setup page, and returns the code an
 * authenticator app shows now for it.
 */
export async function getAuthenticatorCodeForSetupPage(page: Page): Promise<string> {
  return getAuthenticatorCodeForKey(await readAuthenticatorSetupKey(page));
}
