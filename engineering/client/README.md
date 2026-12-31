# Client

The web client: a Next.js app, built as static pages, that PAs, state and
Commission staff, and the public use in a browser.

## Developer Setup

Follow the [prerequisites](../../README.md#prerequisites) in the root README,
then, from this directory:

```bash
cp .env.example .env   # local settings; public NEXT_PUBLIC_* values only, never secrets
pnpm install
pnpm dev
```

The client is then at <http://localhost:3000>.

## Storybook

Every story is shown as a signed-in user (`.storybook/mocks/auth.ts`), and its
API calls go to a mock API on <http://localhost:4010>. Start the mock API
first:

```bash
just mock-api    # from the repository root
pnpm storybook   # from this directory
```

To use another API, set `STORYBOOK_API_BASE_URL` to its address.

## The API client

`src/api/schema.d.ts` is generated from `engineering/api/openapi.json`. After
changing an API route, run `just generate` from the repository root and commit
the result; CI fails while they differ
([ADR-0013](../adrs/0013-generated-api-client-and-mocks.md)).

To run the client without the API, use the mock API, which answers each route
with the examples in `openapi.json`:

```bash
just mock-api                                             # from the repository root
NEXT_PUBLIC_API_BASE_URL=http://localhost:4010 pnpm dev   # from this directory
```

## Key dependencies

| Package                                                | Purpose                                                                                                          | Docs                                    |
| ------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------- | --------------------------------------- |
| [openapi-typescript](https://openapi-ts.dev/)          | Generates `src/api/schema.d.ts` from the API's OpenAPI document                                                  | <https://openapi-ts.dev/>               |
| [openapi-fetch](https://openapi-ts.dev/openapi-fetch/) | The typed API client in `src/lib/api.ts`                                                                         | <https://openapi-ts.dev/openapi-fetch/> |
| [Prism](https://github.com/stoplightio/prism) (Docker) | `just mock-api`: a mock API from the document, never installed in the app                                        | <https://docs.stoplight.io/docs/prism/> |
| [qrcode.react](https://github.com/zpao/qrcode.react)   | Draws the TOTP enrolment QR code on the login page ([ADR-0024](../adrs/0024-qrcode-react-for-totp-enrolment.md)) | <https://github.com/zpao/qrcode.react>  |
| [webpack](https://webpack.js.org/)                     | Storybook's bundler; `next build` uses Turbopack                                                                 | <https://webpack.js.org/>               |

## Dependency overrides

`pnpm.overrides` in `package.json` lifts transitive dependencies past
security advisories their parents haven't picked up yet. Remove each when
its parent's own range includes the fixed version.

| Override                                                      | Why                                                                                  |
| ------------------------------------------------------------- | ------------------------------------------------------------------------------------ |
| `serve>compression` `^1.8.2`                                  | serve 14.2.7 pins 1.8.1 (high advisory)                                              |
| `@storybook/builder-webpack5>webpack-dev-middleware` `^7.4.6` | Storybook 10.6 asks for `^6.1.2` (high, fixed in 7.4.6)                              |
| `parse5@7` `^8.1.1`                                           | pa11y-ci's cheerio asks for `^7.3.0` (high, no 7.x fix)                              |
| `minimatch@9` and `minimatch@10` `^11.0.8`                    | Development tools such as Storybook ask for 9.x or 10.x, which have known advisories |
| `css-what@6` `^8.1.0`                                         | css-select and cheerio-select ask for `^6`; 8.1.0 fixes three advisories             |
