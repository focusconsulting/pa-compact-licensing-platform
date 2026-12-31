# End-to-end tests

Playwright tests of the whole system: the client, the API, and the local
mocks. The tests sign in through the Cognito mock as a deployed environment
asks: the browser proves it knows the password without sending it, then gives
a code from the user's authenticator app.
Every page a test visits is scanned with axe for WCAG 2.1
A and AA, colour contrast included (constitution Principle V).

```bash
just up     # in one terminal, from the repo root
just e2e    # in another
```

The tests do not use the dev server on port 3000. `just e2e` builds the
client's static export, and Playwright serves it on port 3200 under the
Content-Security-Policy CloudFront sends in AWS
([`serve-client.mts`](serve-client.mts)): the directives in
[`content-security-policy.json`](../infrastructure/iac/components/app/opentofu/content-security-policy.json),
which `headers.tf` also reads, with `http://localhost:*` standing in for
Cognito and the documents bucket. A test fails if a page it loads breaks the
policy or arrives without one. The API must allow that origin: `CORS_ORIGINS`
in `engineering/api/.env` lists `http://localhost:3200`, as
[`.env.example`](../api/.env.example) does.

`E2E_BASE_URL` points the tests at a client that is already running on this
machine beside the local services, which must send the policy itself. It
cannot point at a deployed site: the tests take each sign-in code from the
local Cognito mock. CI runs them on every pull request, against the
same local stack, in [`e2e.yml`](../../.github/workflows/e2e.yml); the test
step must finish in 5 minutes. The `E2E / e2e` check is required to merge into
`main`.

## Writing tests

- One spec per user flow: the path where everything succeeds, and at least one
  error path.
- `test.describe`, `test`, and `test.step` titles are written for a
  non-technical reader; the product manager reviews them.
- Import `test` and `expect` from [`tests/fixtures.ts`](tests/fixtures.ts) and
  call `expectAccessible(page)` on every page the test reaches.
- Sign in as a user from
  [`engineering/mocks/cognito/users.json`](../mocks/cognito/users.json) with
  `signIn`, which enters the user's current code. Cognito accepts each code
  only once, so two tests that run at the same time and type a code
  themselves sign in as different users.
  `signIn(page, demoPa("sam.submitted"))` signs in as a PA from
  `just seed demo` ([`docs/demo.md`](../docs/demo.md) lists them), which CI
  loads. Locally, run `just seed demo` once `just up` is running.
- A test of a new PA account creates it with `makeNewPaEmail()`, which is
  different on every run, and reads the code Cognito would have emailed with
  `waitForLatestEmailedCode(email)`, from the Cognito mock's record of its email.
  A code the API emails, such as the one that confirms a PA's new email
  address, is read from maildev with `latestCodeEmailedByApi(email)`. The
  Worker sends that email, so `just up` starts it, and so does CI.
- A test that changes a PA's email or password creates the PA, so the demo PAs
  other tests sign in as keep theirs.
- Some tests change what they use: `application.spec.ts` changes Ned
  Bar-Ended's application, the test of an invited staff member sets up an
  authenticator app for `backfill@example.com`, and `staff-profile.spec.ts`
  changes the password of `casey.admin@example.org`. Before running the tests
  again, stop `just up` and reset the local data, from the repo root:

  ```bash
  (cd engineering/api && just infra)   # deletes the local data
  just up                              # in one terminal
  just seed demo                       # in another, once `just up` is running
  ```

  `just up` is restarted because `just infra` gives the local Cognito new
  signing keys, which a running API does not know.
