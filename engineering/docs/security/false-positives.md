# Accepted findings

Every finding the security scans report but don't fail on is listed here,
with why and until when. A scanner's own ignore file holds the ID; this
register holds the reason. Remove an entry, and its ignore, when its
condition clears or it expires; an expired entry is a defect.

Accept a finding only when it doesn't apply to us, or when its fix isn't
released or is younger than the 14-day release age; otherwise fix it. Each
scan's ignore file:

| Scan | Ignore file | Holds |
|---|---|---|
| CodeQL | `.github/codeql/ignore.tsv` | Rule ID and file, tab-separated |
| pip-audit | `engineering/api/.pip-audit-ignore` | Vulnerability ID |
| pnpm audit | `pnpm.auditConfig.ignoreGhsas` in `engineering/client/package.json` and `engineering/e2e/package.json` | GHSA ID |
| Trivy | `.trivyignore.yaml` | CVE or GHSA ID, with an `expired_at` date after which it fails again |
| ZAP | `.zap/rules.tsv` | Plugin ID, marked `IGNORE` |

Checkov is report-only: it lists its findings and never fails a build. Its
findings are therefore recorded in bulk below rather than ignored one by one.

| Scanner | ID | Where | Why accepted | Ignored in | Until |
|---|---|---|---|---|---|
| ZAP | 10038 CSP header not set (medium) | staging, every page | Accepted before CloudFront had a response headers policy. The policy in `headers.tf` now sets this header. | `.zap/rules.tsv` | A scan of an environment deployed with that policy confirms the header |
| ZAP | 10020 anti-clickjacking header missing (medium) | staging, every page | As above. | `.zap/rules.tsv` | As above |
| pnpm audit | GHSA-ghv9-86vm-4v8m `cross-spawn` command injection on Windows (critical) | `engineering/client`, through `eslint` | The fix, 7.1.0, was released on 2026-11-28, inside the 14-day release age. It is reached only through a development tool, and nothing here runs on Windows. | `pnpm.auditConfig.ignoreGhsas` | 2026-12-12, when 7.1.0 is 14 days old |
| pnpm audit | GHSA-m6qr-m48x-3xhh `cross-spawn` argument injection on Windows (high) | `engineering/client`, through `eslint` | As GHSA-ghv9-86vm-4v8m: the same fix, 7.1.0. | `pnpm.auditConfig.ignoreGhsas` | 2026-12-12, when 7.1.0 is 14 days old |
| pnpm audit | GHSA-w3gc-668g-rf8f `cross-spawn` command injection on Windows (high) | `engineering/client`, through `eslint` | As GHSA-ghv9-86vm-4v8m. Its fix, 7.1.1, was released on 2026-11-28, inside the 14-day release age. | `pnpm.auditConfig.ignoreGhsas` | 2026-12-12, when 7.1.1 is 14 days old |
| pnpm audit | GHSA-c6wh-w8c3-cv3g `glob` absolute `ignore` pattern bypassed (moderate) | `engineering/client`, through Storybook's `flat-cache@3` and `rimraf@3` | The fix is in glob 14, with no 7.x release. `flat-cache` calls `rimraf` with `glob: false`, so glob never runs, and nothing passes it an `ignore` pattern. | `pnpm.auditConfig.ignoreGhsas` | Storybook no longer depends on `flat-cache@3` |
| pnpm audit | GHSA-4x64-245j-54h4 `css-what` passes selector delimiters through unescaped (moderate) | `engineering/client`, through Storybook's `html-webpack-plugin` and `pa11y-ci`'s `cheerio` | The fix, 8.1.0, was released on 2026-12-02, inside the 14-day release age. Only development tools reach it, and they parse selectors from this repository's own code, not from users. | `pnpm.auditConfig.ignoreGhsas` | 2026-12-16, when 8.1.0 is 14 days old |
| pnpm audit | GHSA-2xp8-p559-r942 `css-what` deeply nested selectors overflow the parser's stack (moderate) | As GHSA-4x64-245j-54h4 | As GHSA-4x64-245j-54h4: the same fix, 8.1.0. | `pnpm.auditConfig.ignoreGhsas` | 2026-12-16, when 8.1.0 is 14 days old |
| pnpm audit | GHSA-9j36-46c5-8qff `css-what` writing out deeply nested selectors overflows the stack (moderate) | As GHSA-4x64-245j-54h4 | As GHSA-4x64-245j-54h4: the same fix, 8.1.0. | `pnpm.auditConfig.ignoreGhsas` | 2026-12-16, when 8.1.0 is 14 days old |
| pnpm audit | GHSA-42h4-gpjh-8xhf `domutils` many nodes in a deep or wide document make `removeSubsets()` use excessive CPU (high) | `engineering/client`, through Storybook's `html-webpack-plugin` (`renderkid`'s `css-select@4`) and `pa11y-ci`'s `cheerio` | The fix is in domutils 4.1.0, with no 2.x or 3.x release. The newest `renderkid` and `cheerio` still ask for domutils 2 and 3, and domutils 4 needs a newer `domhandler` than they use, so an override would break them. Only development tools reach it, and they parse this repository's own pages, not documents from users. | `pnpm.auditConfig.ignoreGhsas` | `renderkid` and `cheerio` depend on domutils 4.1.0 or later |
| pnpm audit | GHSA-qx47-vpjg-465w `domutils` deeply nested documents make `find()` and `findAll()` take quadratic time (moderate) | `engineering/client`, through `pa11y-ci`'s `cheerio` | As GHSA-42h4-gpjh-8xhf: the same fix, 4.1.0. | `pnpm.auditConfig.ignoreGhsas` | As GHSA-42h4-gpjh-8xhf |
| pnpm audit | GHSA-f3vc-4w2g-4762 `domutils` deeply nested documents overflow the stack during text extraction (moderate) | As GHSA-42h4-gpjh-8xhf | As GHSA-42h4-gpjh-8xhf: the same fix, 4.1.0. | `pnpm.auditConfig.ignoreGhsas` | As GHSA-42h4-gpjh-8xhf |
| pnpm audit | GHSA-5pwf-qwq7-cwxj `domutils` deeply nested documents overflow the stack in `findOne()`, `existsOne()`, and `getElementById()` (moderate) | As GHSA-42h4-gpjh-8xhf | As GHSA-42h4-gpjh-8xhf: the same fix, 4.1.0. | `pnpm.auditConfig.ignoreGhsas` | As GHSA-42h4-gpjh-8xhf |
| pnpm audit | GHSA-pvqx-4ghw-x6gp `domutils` comparing the positions of deeply nested nodes takes quadratic time (moderate) | As GHSA-42h4-gpjh-8xhf | As GHSA-42h4-gpjh-8xhf: the same fix, 4.1.0. | `pnpm.auditConfig.ignoreGhsas` | As GHSA-42h4-gpjh-8xhf |
| Checkov | 61 OpenTofu checks | `engineering/infrastructure/iac/` | Report-only. `just scan-iac` lists them. | none (report-only) | Checkov is made to fail the build |
| Checkov | CKV_GHA_7 | `.github/workflows/deploy.yml` | The `environment` input selects a GitHub Environment from a fixed list, and that Environment's protection rules gate the run; it changes no build input. | none (report-only) | permanent |
| Checkov | CKV_DOCKER_2 | `engineering/api/Dockerfile` | ECS runs the container's health check (`/api/health/live`, `ecs.tf`), and the ALB checks readiness. | none (report-only) | permanent |
| Checkov | CKV_DOCKER_3 | `engineering/mocks/cognito/Dockerfile` | The Cognito mock is local tooling, never built for or deployed to AWS. | none (report-only) | permanent |
| CodeQL | py/weak-sensitive-data-hashing (high) | `engineering/api/staff_cli/__main__.py`, `_site_access_cookie` | The hashed password is generated by OpenTofu as 32 random letters and digits (`site_access.tf`), not chosen by a person, so it cannot be found by guessing and a slow password hash would protect nothing. The hash is sent as a cookie over HTTPS, never stored, and grants no more than the cookie itself. | `.github/codeql/ignore.tsv` | permanent |
| CodeQL | py/clear-text-storage-sensitive-data (high) | `engineering/mocks/cognito/create_local_pool.py`, `_save_authenticator_keys` | The Cognito mock saves each local user's authenticator secret key in a file in its Docker volume, so that `just totp` and the end-to-end tests can compute the user's sign-in codes. The users exist only in that container, and the mock is never built for or deployed to AWS. | `.github/codeql/ignore.tsv` | permanent |

ZAP's low and informational alerts (missing HSTS, Permissions-Policy,
cross-origin isolation, and X-Content-Type-Options headers; the `Server`
header; timestamps in bundled scripts) don't fail the scan. The headers are set by
the response headers policy in `headers.tf`; the rest are triaged with each
nightly report.
