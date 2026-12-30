# PA Compact Licensing API

## Getting started

See the prerequisites in the [root README](../../README.md#prerequisites).
Docker must be running.

Set your local environment variables. The example values work as-is
against `just infra`:

```shell
cp .env.example .env
```

Variables already exported in your shell take precedence over `.env`; see
[Troubleshooting](../../README.md#troubleshooting) if settings fail to
validate.

### 1. Install dependencies

This step should be run once.

```bash
just install
```

### 2. Start local infrastructure (Postgres and more)

This should be run before launching the service. Everytime it is invoked, the data in services is reset.

```bash
just infra
```

Then load local users with `just seed` (from [`seed/users.sql`](./seed/users.sql); safe to rerun).
`just seed demo` adds a practitioner for every application, privilege, and license status
([`seed/demo.py`](./seed/demo.py)); [`docs/demo.md`](../docs/demo.md) lists who to sign in as.
Migrations hold schema only; seed data lives in `seed/` and never reaches the production image.

### 3. Run the API with hot reload

```bash
just dev
```

Visit <http://localhost:8000/docs> to see the endpoints exposed.

Events are delivered to their handlers, and email is sent, only while the Worker runs
([ADR-0012](../adrs/0012-outbox-dispatcher.md)). Run it beside the API:

```bash
just worker
```

Scheduled jobs ([`licensing_api/jobs.py`](./licensing_api/jobs.py)) run in AWS on an
EventBridge schedule; locally there is no scheduler, so run one by name with
`just job <name>`.

To check how emails look, `just email-preview` sends every template, filled with
sample data, to maildev at <http://localhost:1080>. Name templates to send only those,
and pass `--to` to choose the address.

### 4. Stop infrastructure

```bash
just infra-down
```

## Running tests

Tests never touch your local data. Each run drops and recreates its own empty
database, `<DB_NAME>_test`, and migrates it ([`conftest.py`](./conftest.py)).
Arguments to `just test` go to pytest.

```bash
# Run all tests
just test

# Run one file
just test tests/test_health.py

# Run a specific test by name
just test -k test_live_returns_200

# Run with coverage report printed to terminal
just test-coverage

# Open HTML coverage report in browser
just test-coverage-report
```

## Linting and formatting

```bash
# Run all linting (ruff + pyright)
just lint

# Auto-fix and format code
just format

# Type check only
just typecheck
```

## Building the Docker image

```bash
just build
```

This builds the production (`app`) stage and tags the image as `pa-compact-api:latest` and
`pa-compact-api:<git-sha>`.

## Architecture

FastAPI application served by Uvicorn (development) and Gunicorn over TLS
(containers, [ADR-0019](../adrs/0019-tls-between-load-balancer-and-api.md)),
targeting Python 3.13. The rules this code follows are in
the [engineering constitution](../engineering-constitution.md).

**Request lifecycle:**

1. `CORSMiddleware` → `UnhandledExceptionMiddleware` →
   `RequestLoggingMiddleware` (registered outermost-first, executed
   innermost-first)
2. FastAPI exception handlers normalize `AppError`, `HTTPException`, and
   `RequestValidationError` into `{"code": "...", "details": [...]}`
   JSON responses
3. Secured routes inject `get_auth_claims`, which validates a Cognito ID
   token against the pool's JWKS and returns
   `AuthClaims(sub: UUID, email: str)`
4. Every `/api` route declares who may call it with `require(permission)`
   or `public()`; what each role and permission allows is in
   [Roles and Permissions](../docs/roles-and-permissions.md)

**Layers:** `routes/` (HTTP handlers and their Pydantic models),
`repo/` (async query functions), `migrations.py` (yoyo migrations run
at startup).

**Backing services:**

- PostgreSQL: primary store, async via asyncpg and SQLModel
- AWS Cognito: identity provider

**Observability:** structured JSON logs for all app and Uvicorn output
([ADR-0001](../adrs/0001-structured-json-logging.md));
OpenTelemetry traces exported over OTLP/gRPC.

## All available tasks

```
just --list
```

## Key frameworks and dependencies

| Package                                                                           | Purpose                         | Docs                                                         |
|-----------------------------------------------------------------------------------|---------------------------------|--------------------------------------------------------------|
| [FastAPI](https://fastapi.tiangolo.com/)                                          | Web framework                   | <https://fastapi.tiangolo.com/>                                |
| [Uvicorn](https://www.uvicorn.org/)                                               | ASGI server (development)       | <https://www.uvicorn.org/>                                     |
| [Gunicorn](https://gunicorn.org/)                                                 | WSGI/ASGI server (production)   | <https://docs.gunicorn.org/>                                   |
| [asyncpg](https://magicstack.github.io/asyncpg/current/)                          | Async PostgreSQL client         | <https://magicstack.github.io/asyncpg/current/>                |
| [SQLModel](https://sqlmodel.tiangolo.com/)                                        | Async ORM (SQLAlchemy + Pydantic) | <https://sqlmodel.tiangolo.com/>                               |
| [greenlet](https://greenlet.readthedocs.io/)                                      | Required for SQLAlchemy async engine | <https://greenlet.readthedocs.io/>                          |
| [pydantic-settings](https://docs.pydantic.dev/latest/concepts/pydantic_settings/) | Environment-based configuration | <https://docs.pydantic.dev/latest/concepts/pydantic_settings/> |
| [yoyo-migrations](https://ollycope.com/software/yoyo/)                            | Database migrations             | <https://ollycope.com/software/yoyo/>                          |
| [psycopg2](https://www.psycopg.org/docs/)                                         | Sync PostgreSQL driver (yoyo)   | <https://www.psycopg.org/docs/>                                |
| [opentelemetry-api/sdk](https://opentelemetry-python.readthedocs.io/)             | OTel tracing and metrics SDK    | <https://opentelemetry-python.readthedocs.io/>                 |
| [opentelemetry-instrumentation-fastapi](https://opentelemetry-python-contrib.readthedocs.io/) | Auto-instrument FastAPI requests | <https://opentelemetry-python-contrib.readthedocs.io/> |
| [opentelemetry-instrumentation-asyncpg](https://opentelemetry-python-contrib.readthedocs.io/) | Auto-instrument asyncpg queries  | <https://opentelemetry-python-contrib.readthedocs.io/> |
| [opentelemetry-exporter-otlp-proto-grpc](https://opentelemetry-python.readthedocs.io/) | Export traces/metrics to ADOT sidecar via gRPC | <https://opentelemetry-python.readthedocs.io/> |
| [PyJWT[crypto]](https://pyjwt.readthedocs.io/en/stable/)                          | JWT validation (Cognito ID tokens, [ADR-0018](../adrs/0018-pyjwt-for-cognito-token-verification.md)) | <https://pyjwt.readthedocs.io/en/stable/> |
| [cryptography](https://cryptography.io/en/latest/)                                | The API container's TLS certificate, made at start ([ADR-0019](../adrs/0019-tls-between-load-balancer-and-api.md)) | <https://cryptography.io/en/latest/> |
| [httpx](https://www.python-httpx.org/)                                            | HTTP client (JWKS fetching)     | <https://www.python-httpx.org/>                                |
| [Jinja](https://jinja.palletsprojects.com/en/stable/)                             | Email templates ([ADR-0014](../adrs/0014-email-templates-and-smtp.md)) | <https://jinja.palletsprojects.com/en/stable/> |
| [boto3](https://boto3.amazonaws.com/v1/documentation/api/latest/index.html)       | Documents bucket: presigned links, scan tags ([ADR-0017](../adrs/0017-s3-client.md)) | <https://boto3.amazonaws.com/v1/documentation/api/latest/index.html> |
| [pycognito](https://github.com/NabuCasa/pycognito)                                | Signs the staff tool in to Cognito without sending the password; not in the image ([ADR-0027](../adrs/0027-pycognito-for-command-line-sign-in.md)) | <https://github.com/NabuCasa/pycognito> |
| [uv](https://docs.astral.sh/uv/)                                                  | Dependency management           | <https://docs.astral.sh/uv/>                                   |
| [pytest](https://docs.pytest.org/en/9.0.x/)                                       | Test framework                  | <https://docs.pytest.org/en/9.0.x/>                            |
| [pytest-asyncio](https://pytest-asyncio.readthedocs.io/en/stable/)                | Async test support              | <https://pytest-asyncio.readthedocs.io/en/stable/>             |
| [asgi-lifespan](https://github.com/florimondmanca/asgi-lifespan)                  | ASGI lifespan for tests         | <https://github.com/florimondmanca/asgi-lifespan>               |
| [boto3-stubs](https://youtype.github.io/boto3_stubs_docs/mypy_boto3_s3/)           | Types for the S3 client (dev)   | <https://youtype.github.io/boto3_stubs_docs/mypy_boto3_s3/>  |
| [ruff](https://docs.astral.sh/ruff/)                                              | Linter and formatter            | <https://docs.astral.sh/ruff/>                                 |
| [pyright](https://microsoft.github.io/pyright/)                                   | Static type checker             | <https://microsoft.github.io/pyright/>                         |

<!--
Thu Apr 16 14:18:03 EDT 2026
-->
