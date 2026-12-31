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
| pnpm audit | GHSA-42h4-gpjh-8xhf `domutils` many nodes in a deep or wide document make `removeSubsets()` use excessive CPU (high) | `engineering/client`, through Storybook's `html-webpack-plugin` (`renderkid`'s `css-select@4`) and `pa11y-ci`'s `cheerio` | The fix is in domutils 4.1.0, with no 2.x or 3.x release. The newest `renderkid` and `cheerio` still ask for domutils 2 and 3, and domutils 4 needs a newer `domhandler` than they use, so an override would break them. Only development tools reach it, and they parse this repository's own pages, not documents from users. | `pnpm.auditConfig.ignoreGhsas` | `renderkid` and `cheerio` depend on domutils 4.1.0 or later |
| pnpm audit | GHSA-qx47-vpjg-465w `domutils` deeply nested documents make `find()` and `findAll()` take quadratic time (moderate) | `engineering/client`, through `pa11y-ci`'s `cheerio` | As GHSA-42h4-gpjh-8xhf: the same fix, 4.1.0. | `pnpm.auditConfig.ignoreGhsas` | As GHSA-42h4-gpjh-8xhf |
| pnpm audit | GHSA-f3vc-4w2g-4762 `domutils` deeply nested documents overflow the stack during text extraction (moderate) | As GHSA-42h4-gpjh-8xhf | As GHSA-42h4-gpjh-8xhf: the same fix, 4.1.0. | `pnpm.auditConfig.ignoreGhsas` | As GHSA-42h4-gpjh-8xhf |
| pnpm audit | GHSA-5pwf-qwq7-cwxj `domutils` deeply nested documents overflow the stack in `findOne()`, `existsOne()`, and `getElementById()` (moderate) | As GHSA-42h4-gpjh-8xhf | As GHSA-42h4-gpjh-8xhf: the same fix, 4.1.0. | `pnpm.auditConfig.ignoreGhsas` | As GHSA-42h4-gpjh-8xhf |
| pnpm audit | GHSA-pvqx-4ghw-x6gp `domutils` comparing the positions of deeply nested nodes takes quadratic time (moderate) | As GHSA-42h4-gpjh-8xhf | As GHSA-42h4-gpjh-8xhf: the same fix, 4.1.0. | `pnpm.auditConfig.ignoreGhsas` | As GHSA-42h4-gpjh-8xhf |
| pnpm audit | GHSA-67qx-9g9r-35qr `domutils` nested items in an RSS or Atom feed make `getFeed()` build exponentially many media objects (high) | As GHSA-42h4-gpjh-8xhf | As GHSA-42h4-gpjh-8xhf: the same fix, 4.1.0. Neither `renderkid` nor `cheerio` calls `getFeed()`. | `pnpm.auditConfig.ignoreGhsas` | As GHSA-42h4-gpjh-8xhf |
| pnpm audit | GHSA-8hjf-fpv2-qp3w `html-minifier-terser` long runs of whitespace and other characters take quadratic time (high) | `engineering/client`, through Storybook's `html-webpack-plugin` | No version of `html-minifier-terser` has a fix. Its replacement, `html-minifier`, is an ES module only, and the newest `html-webpack-plugin` loads `html-minifier-terser` with `require()`, so an override would break it. Only `pnpm build-storybook` runs it, on the one page Storybook builds from its own template and this repository's settings, never on text from users. | `pnpm.auditConfig.ignoreGhsas` | `html-webpack-plugin` no longer depends on `html-minifier-terser`, or a fixed version of it is released |
| pnpm audit | GHSA-fqqw-8w82-9whr `html-minifier-terser` can turn escaped template delimiters into working ones (high) | As GHSA-8hjf-fpv2-qp3w | As GHSA-8hjf-fpv2-qp3w. No template engine processes the page after it is minified. | `pnpm.auditConfig.ignoreGhsas` | As GHSA-8hjf-fpv2-qp3w |
| pnpm audit | GHSA-rhj3-8v7v-9x9v `html-minifier-terser` can turn the content of `noscript`, `noframes`, and `noembed` elements into scripts that run (moderate) | As GHSA-8hjf-fpv2-qp3w | As GHSA-8hjf-fpv2-qp3w. | `pnpm.auditConfig.ignoreGhsas` | As GHSA-8hjf-fpv2-qp3w |
| pnpm audit | GHSA-64vc-xmc6-68xc `html-minifier-terser` can shorten a safe link into a `javascript:` link or one to another site (moderate) | As GHSA-8hjf-fpv2-qp3w | As GHSA-8hjf-fpv2-qp3w. Storybook does not turn on `minifyURLs`, the option it affects. | `pnpm.auditConfig.ignoreGhsas` | As GHSA-8hjf-fpv2-qp3w |
| pnpm audit | GHSA-w94h-pxwq-2r67 `html-minifier-terser` can end a script element early when it minifies a template inside it (moderate) | As GHSA-8hjf-fpv2-qp3w | As GHSA-8hjf-fpv2-qp3w. Storybook does not turn on `processScripts`, the option it affects. | `pnpm.auditConfig.ignoreGhsas` | As GHSA-8hjf-fpv2-qp3w |
| pnpm audit | GHSA-8qm5-hj8f-2jcg `html-minifier-terser` reads some malformed HTML differently than browsers do (moderate) | As GHSA-8hjf-fpv2-qp3w | As GHSA-8hjf-fpv2-qp3w. | `pnpm.auditConfig.ignoreGhsas` | As GHSA-8hjf-fpv2-qp3w |
| pnpm audit | GHSA-xj2w-hgmw-33h3 `html-minifier-terser` can let escaped text in CSS and JavaScript attributes run as code (moderate) | As GHSA-8hjf-fpv2-qp3w | As GHSA-8hjf-fpv2-qp3w. Storybook does not turn on `minifyJS` or `minifyCSS`, the options it affects. | `pnpm.auditConfig.ignoreGhsas` | As GHSA-8hjf-fpv2-qp3w |
| pnpm audit | GHSA-xwg2-h89f-j6f4 `html-minifier-terser` can read separate pieces of text as one template block and drop the HTML between them (moderate) | As GHSA-8hjf-fpv2-qp3w | As GHSA-8hjf-fpv2-qp3w. | `pnpm.auditConfig.ignoreGhsas` | As GHSA-8hjf-fpv2-qp3w |
| pnpm audit | GHSA-p9q2-3w37-w9wr `minimatch` some file name patterns take excessive CPU to compile (moderate) | `engineering/client`, through development tools such as Storybook's `fork-ts-checker-webpack-plugin` | The fix, 11.0.25, was released on 2026-12-25 and is younger than the 14-day release age. Versions 9 and 10 have other known vulnerabilities. Only development tools reach it, and they compile patterns from this repository and its tools, not from users. | `pnpm.auditConfig.ignoreGhsas` | 2027-01-09, when 11.0.25 is old enough to install: raise the `minimatch` overrides to it |
| pnpm audit | GHSA-x3pc-7mcg-p4r2 `minimatch` some patterns make its cache hold about 50 MB each until Node.js runs out of memory (moderate) | As GHSA-p9q2-3w37-w9wr | As GHSA-p9q2-3w37-w9wr. The fix, 11.0.14, was released on 2026-12-17 and is younger than the 14-day release age; 11.0.25 has it too. | `pnpm.auditConfig.ignoreGhsas` | As GHSA-p9q2-3w37-w9wr |
| pnpm audit | GHSA-69rp-mmxg-f33g `minimatch` and `@isaacs/nonrecursive-glob-match`, which it uses, keep memory for patterns their cache should have dropped (moderate) | As GHSA-p9q2-3w37-w9wr | As GHSA-p9q2-3w37-w9wr. The fixes, `minimatch` 11.0.23 and `@isaacs/nonrecursive-glob-match` 1.1.11, were released on 2026-12-25 and are younger than the 14-day release age. `minimatch` 11.0.25 has the fix and installs a fixed `@isaacs/nonrecursive-glob-match`. | `pnpm.auditConfig.ignoreGhsas` | As GHSA-p9q2-3w37-w9wr |
| pnpm audit | GHSA-25qv-j4h4-x525 `ws` some WebSocket frames keep the process busy parsing them, so it answers nothing else (high) | `engineering/client`, through development tools: Storybook's development server, and `puppeteer` under the `pa11y-ci` accessibility scan | The fix, 8.23.4, was released on 2026-12-18 and is younger than the 14-day release age. Only development tools use `ws`: Storybook's server talks to the developer's own browser, and `puppeteer` to the Chrome it starts. No user can connect to either. | `pnpm.auditConfig.ignoreGhsas` | 2027-01-02, when 8.23.4 is old enough to install: update `ws` to it |
| pnpm audit | GHSA-8862-65x6-997w `ws` goes on decompressing a message after it has passed the size limit (high) | As GHSA-25qv-j4h4-x525 | As GHSA-25qv-j4h4-x525: the same fix, 8.23.4. | `pnpm.auditConfig.ignoreGhsas` | As GHSA-25qv-j4h4-x525 |
| Checkov | 61 OpenTofu checks | `engineering/infrastructure/iac/` | Report-only. `just scan-iac` lists them. | none (report-only) | Checkov is made to fail the build |
| Checkov | CKV_GHA_7 | `.github/workflows/deploy.yml` | The `environment` input selects a GitHub Environment from a fixed list, and that Environment's protection rules gate the run; it changes no build input. | none (report-only) | permanent |
| Checkov | CKV_DOCKER_2 | `engineering/api/Dockerfile` | ECS runs the container's health check (`/api/health/live`, `ecs.tf`), and the ALB checks readiness. | none (report-only) | permanent |
| Checkov | CKV_DOCKER_3 | `engineering/mocks/cognito/Dockerfile` | The Cognito mock is local tooling, never built for or deployed to AWS. | none (report-only) | permanent |
| CodeQL | py/weak-sensitive-data-hashing (high) | `engineering/api/staff_cli/__main__.py`, `_build_site_access_cookie` | The hashed password is generated by OpenTofu as 32 random letters and digits (`site_access.tf`), not chosen by a person, so it cannot be found by guessing and a slow password hash would protect nothing. The hash is sent as a cookie over HTTPS, never stored, and grants no more than the cookie itself. | `.github/codeql/ignore.tsv` | permanent |
| CodeQL | py/clear-text-storage-sensitive-data (high) | `engineering/mocks/cognito/create_local_pool.py`, `_save_authenticator_keys` | The Cognito mock saves each local user's authenticator secret key in a file in its Docker volume, so that `just totp` and the end-to-end tests can compute the user's sign-in codes. The users exist only in that container, and the mock is never built for or deployed to AWS. | `.github/codeql/ignore.tsv` | permanent |

ZAP's low and informational alerts (missing HSTS, Permissions-Policy,
cross-origin isolation, and X-Content-Type-Options headers; the `Server`
header; timestamps in bundled scripts) don't fail the scan. The headers are set by
the response headers policy in `headers.tf`; the rest are triaged with each
nightly report.
