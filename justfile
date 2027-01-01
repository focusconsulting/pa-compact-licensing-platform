# The whole system, run locally with no AWS account. See "Run the whole system
# locally" in README.md. Per-app commands live in engineering/api/justfile and
# engineering/client/package.json.

compose := "docker compose -p pa-compact -f engineering/api/docker-compose.yaml"

# Where `just staff` and `just user` act: `local`, or a deployed environment (`just env=staging staff ...`)
env := "local"

# Show available commands
default:
    @just --list

# Start everything: local services, migrations, seed data, then the API, Worker, and client (Ctrl-C stops them); `just up <env>` signs in with that environment's Cognito pool instead of the mock
up cognito="local": install services
    #!/usr/bin/env bash
    set -euo pipefail
    if [ "{{ cognito }}" != local ]; then
        exports=$(cd engineering/infrastructure && just cognito-env {{ cognito }})
        eval "$exports"
    fi
    (cd engineering/api && just migrate && just seed)
    trap 'kill 0' EXIT
    (cd engineering/api && just dev) & (cd engineering/api && just worker) & (cd engineering/client && pnpm dev) & wait

# Install API and client dependencies, and create local settings files from the examples if missing
install:
    test -f engineering/api/.env || cp engineering/api/.env.example engineering/api/.env
    test -f engineering/client/.env || cp engineering/client/.env.example engineering/client/.env
    cd engineering/api && uv sync
    cd engineering/client && pnpm install

# Start the local services in the background (Postgres, maildev, RustFS, the malware scanner, Cognito mock, FSMB mock, NCCPA mock, Stripe mock) and wait until ready
services:
    {{ compose }} --profile scanner up -d --wait --build
    {{ compose }} run --rm rustfs-init >/dev/null

# Stop the local services
down:
    {{ compose }} --profile scanner --profile stripe-sandbox down

# `just up` with a Stripe sandbox in place of the mock, so payments use Stripe's own page (engineering/docs/stripe.md); set STRIPE_SECRET_KEY to the sandbox's key first
up-stripe:
    #!/usr/bin/env bash
    set -euo pipefail
    : "${STRIPE_SECRET_KEY:?Set STRIPE_SECRET_KEY to a key for your Stripe sandbox}"
    export STRIPE_API_URL=https://api.stripe.com
    STRIPE_WEBHOOK_SECRET=$({{ compose }} run --rm stripe-cli listen --print-secret)
    export STRIPE_WEBHOOK_SECRET
    {{ compose }} --profile stripe-sandbox up -d stripe-cli
    trap '{{ compose }} --profile stripe-sandbox stop stripe-cli' EXIT
    just up

# Load local seed data from engineering/api/seed/: `users` (safe to rerun), or `demo` (docs/demo.md)
seed name="users":
    cd engineering/api && just seed {{ name }}

# Print the authenticator code for a local user, such as `just totp alex.admin@example.org`
totp email:
    cd engineering/api && just totp {{ email }}

# Sign in (`just staff login`), then create, reinvite, change the grants of, or deactivate a staff account as yourself (engineering/docs/staff-accounts.md); `just env=<env> staff ...` acts on a deployed environment
[positional-arguments]
staff *args:
    cd engineering/api && just env={{ env }} staff "$@"

# Make a staff member set up a new authenticator app at their next sign-in (engineering/docs/staff-accounts.md)
[positional-arguments]
user *args:
    cd engineering/api && just env={{ env }} user "$@"

# Regenerate the API document, then the client's types from it
generate:
    cd engineering/api && just openapi
    cd engineering/client && pnpm generate

# Answer the API's routes with the examples in openapi.json on port 4010 (ADR-0013); any bearer token passes.
# Point the client at it with NEXT_PUBLIC_API_BASE_URL=http://localhost:4010. The image is amd64-only, and
# `-m false` avoids Prism 5.15's multi-process start, which fails on its bundled Node.
mock-api:
    docker run --rm --init --platform linux/amd64 -p 4010:4010 \
        -v "$PWD/engineering/api/openapi.json:/openapi.json:ro" \
        stoplight/prism:5.15.10 mock -m false -h 0.0.0.0 /openapi.json

# Browse FSMB's PDC API in Swagger UI on localhost:8084, its document read live from FSMB (engineering/docs/fsmb.md)
fsmb-docs port="8084":
    docker run --rm --init -p {{port}}:8080 \
        -e URL=https://services-pdc-demo.fsmb.org/swagger/v1/swagger.json \
        swaggerapi/swagger-ui:v5.36.0

# Browse NCCPA's API in Swagger UI on localhost:8085, from the vendored document (engineering/docs/nccpa.md)
nccpa-docs port="8085":
    docker run --rm --init -p {{port}}:8080 \
        -e SWAGGER_JSON=/spec/nccpa_openapi.json \
        -v "$PWD/engineering/api/tests:/spec:ro" \
        swaggerapi/swagger-ui:v5.36.0

# Call fsmb-mock from Swagger UI on localhost:8086: Authorize, then "Try it out" (engineering/docs/fsmb.md). If engineering/api/.env moves the mock off port 8083, give both ports: `just fsmb-try 8086 18083`
fsmb-try port="8086" mock-port="8083": (_try "fsmb" port mock-port "pdc.member_read")

# Call nccpa-mock from Swagger UI on localhost:8087: Authorize, then "Try it out" (engineering/docs/nccpa.md). If engineering/api/.env moves the mock off port 8082, give both ports: `just nccpa-try 8087 18082`
nccpa-try port="8087" mock-port="8082": (_try "nccpa" port mock-port)

_try name port mock-port scopes="":
    #!/usr/bin/env bash
    set -euo pipefail
    spec=$(mktemp -d)
    trap 'rm -rf "$spec"' EXIT
    # mktemp makes a folder only its owner can open. On Linux the Swagger UI container runs as
    # another user, which must be able to read the document.
    chmod 755 "$spec"
    python3 engineering/mocks/try_document.py {{ name }} http://localhost:{{ mock-port }} > "$spec/openapi.json"
    docker run --rm --init -p {{ port }}:8080 -v "$spec:/spec:ro" \
        -e SWAGGER_JSON=/spec/openapi.json -e TRY_IT_OUT_ENABLED=true -e DOC_EXPANSION=full \
        -e OAUTH_CLIENT_ID=local-{{ name }}-client -e OAUTH_CLIENT_SECRET=local-{{ name }}-secret \
        -e OAUTH_SCOPES={{ scopes }} \
        swaggerapi/swagger-ui:v5.36.0

# Run the end-to-end tests against the running system (start it with `just up` first), with a fresh build of the client, as a deploy builds it, served under the deployed Content-Security-Policy
e2e:
    cd engineering/client && NEXT_PUBLIC_DEV_SIGN_IN_PASSWORD="" pnpm build && scripts/check-deployed-build.sh
    cd engineering/e2e && pnpm install && pnpm exec playwright install chromium && pnpm test

# Everything CI checks, for the API, client, and e2e specs (the API's tests need `just services`)
check:
    cd engineering/api && just check
    cd engineering/client && pnpm check
    cd engineering/e2e && pnpm typecheck

# Scanner versions. CI's security workflow runs these recipes, so a local run checks what a pull request will.
trivy := "docker run --rm -v trivy-cache:/root/.cache -v /var/run/docker.sock:/var/run/docker.sock -v " + quote(justfile_directory() + ":/repo") + " -w /repo aquasec/trivy:0.76.1"
gitleaks := "docker run --rm -v " + quote(justfile_directory() + ":/repo") + " ghcr.io/gitleaks/gitleaks:v8.30.1"
pip_audit := "uvx pip-audit==2.10.1"
checkov := "uvx checkov==3.3.30"
reports := "security-reports"

# Every scan that fails a pull request on a medium, high, or critical finding (CodeQL runs only in CI)
security: audit-api audit-client scan-image scan-secrets

# Known vulnerabilities in the API's locked dependencies, dev tools included
audit-api:
    cd engineering/api && uv export --frozen --all-groups --no-hashes --no-emit-project --quiet \
        | {{ pip_audit }} --requirement /dev/stdin --disable-pip --no-deps --progress-spinner off \
            $(awk '{ sub(/#.*/, "") } NF { printf "--ignore-vuln %s ", $1 }' .pip-audit-ignore)

# Known vulnerabilities in the client's and the end-to-end specs' locked dependencies, dev tools included
audit-client:
    cd engineering/client && pnpm audit --audit-level moderate
    cd engineering/e2e && pnpm audit --audit-level moderate

# Build the API's production image and scan its OS and Python packages
scan-image:
    docker build --quiet --target app -t licensing-api:security engineering/api
    {{ trivy }} image --quiet --severity MEDIUM,HIGH,CRITICAL --ignorefile .trivyignore.yaml --exit-code 1 licensing-api:security

# Secrets anywhere in the git history
scan-secrets:
    {{ gitleaks }} git /repo --redact --no-banner

# Checkov over the OpenTofu, workflows, and Dockerfiles: reported, never failing
scan-iac:
    {{ checkov }} --directory . --framework terraform github_actions dockerfile \
        --skip-path node_modules --skip-path .terraform --soft-fail --compact --quiet --output github_failed_only

# CycloneDX SBOMs of the API image and the client's shipped dependencies, and the third-party register from them (needs `scan-image` and the client's node_modules)
sbom:
    mkdir -p {{ reports }}
    {{ trivy }} image --quiet --format cyclonedx --output {{ reports }}/api.cdx.json licensing-api:security
    {{ trivy }} fs --quiet --format cyclonedx --output {{ reports }}/client.cdx.json engineering/client
    python3 scripts/security/third-party-register.py {{ reports }}/third-party-register.md \
        "API image={{ reports }}/api.cdx.json" "Client={{ reports }}/client.cdx.json"
