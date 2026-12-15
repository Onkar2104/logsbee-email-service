# LogsBee Email Service

Standalone email API and PostgreSQL-backed delivery queue for LogsBee products. The API accepts and persists requests; a separate worker delivers them through the configured provider.

## Requirements

- Python 3.12
- PostgreSQL 14 or later (database name: `logsbee_email`)
- Docker is optional; it is only used for the local PostgreSQL and Mailpit examples.

## Architecture

FastAPI verifies the service token, renders a versioned Jinja template, and writes an AES-GCM
encrypted queue record to PostgreSQL. A separate async worker uses PostgreSQL notifications
and fallback polling to claim work. Prometheus metrics, Alembic migrations, and independent
maintenance jobs use the same service database. HTTP adapters use HTTPX and SMTP uses
the standard SMTP client in a background thread.

| Path | Purpose |
| --- | --- |
| `app/api/` | API routes, service authentication, and monitoring |
| `app/services/`, `app/templates/` | Delivery state, retries, templates, and branding |
| `app/workers/`, `app/providers/` | Standalone worker and provider adapters |
| `app/models/`, `alembic/` | SQLAlchemy models and the migration chain |
| `app/jobs/`, `scripts/` | Maintenance, guarded database commands, and service credentials |
| `tests/`, `.github/workflows/` | Regression tests and verification workflow |

## Local setup

From PowerShell at the repository root:

```powershell
python --version
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -c "import sys; print(sys.executable)"
python -m pip --version
python -m pip install --upgrade pip
python -m pip install -r requirements-dev.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

The selected interpreter must be Python 3.12 and its path must be under `.venv`. Never put real credentials in `.env.example` or commit `.env`.

On Linux, run the following from the repository root. Use `.venv/bin/python` in
place of `.\.venv\Scripts\python.exe` in the remaining commands.

```bash
python3.12 --version
python3.12 -m venv .venv
source .venv/bin/activate
python -c 'import sys; print(sys.executable)'
python -m pip --version
python -m pip install --upgrade pip
python -m pip install -r requirements-dev.txt
test -e .env || cp .env.example .env
```

## Local PostgreSQL

Use two separate database roles when possible. Grant the development role access to
`logsbee_email` and the integration test role access to `logsbee_email_test`. The migration
role needs permission to create tables and indexes. The test role also needs permission to
create a temporary test schema in its database.

If these databases are missing, run the following in `psql` as the local
PostgreSQL administrator. `\password` prompts for each password interactively.
Reuse the existing roles and databases where already configured.

```sql
CREATE ROLE logsbee_email LOGIN;
\password logsbee_email
CREATE DATABASE logsbee_email OWNER logsbee_email;
CREATE ROLE logsbee_email_test LOGIN;
\password logsbee_email_test
CREATE DATABASE logsbee_email_test OWNER logsbee_email_test;
```

For optional Compose PostgreSQL, set `LOGSBEE_LOCAL_POSTGRES_PASSWORD` privately
in the root `.env` or shell before `docker compose up -d postgres`. Use an
existing local PostgreSQL instance if port 5432 is already in use.

- Set `DATABASE_URL` in the ignored root `.env` or `env/.env.development`. Use
  `postgresql+psycopg://<role>:<password>@127.0.0.1:5432/logsbee_email`.
- Copy `env/.env.test.example` to the ignored `env/.env.test` and set `TEST_DATABASE_URL`
  with the same URL format and the database name `logsbee_email_test`.
- Percent-encode reserved characters in the credentials, for example `@` as `%40`, `#`
  as `%23`, and `%` as `%25`. Edit the files locally to keep URLs out of shell history.

Set `APP_ENVIRONMENT` in the process environment to choose the runtime profile.
The default is `development`. Process variables take precedence over
`env/.env.development` or `env/.env.production`, then the root `.env`, then
application defaults. API, worker and Alembic use that precedence. Development
maintenance also verifies the configured loopback database before running.
To use an optional profile override, copy its `.example` file only if the
ignored destination is missing. Keep credentials in ignored files or a secret store.

Test mode forces the mock provider and disables failover. `TEST_DATABASE_URL`
is read from the process environment, `env/.env.test`, or the legacy ignored
`env/.env`, in that order. The local database command requires the corresponding
URL and verifies the database name before applying migrations.

```powershell
.\.venv\Scripts\python.exe -m scripts.local_database development check
.\.venv\Scripts\python.exe -m scripts.local_database development upgrade
.\.venv\Scripts\python.exe -m scripts.local_database test check
.\.venv\Scripts\python.exe -m scripts.local_database test upgrade
.\.venv\Scripts\python.exe -m pytest -m postgres --require-postgres -q
```

For an authorized production rollout, set `$env:APP_ENVIRONMENT = 'production'`
in PowerShell or `export APP_ENVIRONMENT=production` on Linux. Supply the verified
TLS PostgreSQL URL, encryption keys, provider credentials and authorized sender
before starting any service process. Use `python -m alembic upgrade head` with the
deployment migration role, then `python -m alembic check` to check the schema.
Schedule production maintenance independently with the same profile and a scoped role.

## Start the API

```powershell
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8090 --loop app.core.event_loop:create_event_loop
```

Open Swagger at `http://127.0.0.1:8090/docs`. Liveness is at `/health`; readiness is at `/ready`.

## Start the worker

If the local queue has no encryption key, generate a 32-byte key with Python and
paste the result into `EMAIL_ENCRYPTION_KEY` in your ignored development file.
The API and worker use the same key ring. Keep previous keys available while any
queued emails encrypted with those keys remain.

```powershell
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(32) + '=')"
.\.venv\Scripts\python.exe -m app.workers.email_worker
```

## Development status

The API and worker run as separate processes. Signed service tokens authorize
template and email requests for the registered product. Use `logsbee` or
`docsbee` as the product when registering a local client. The
`template:read`, `email:send`, `email:read`, and `email:manage` permissions
control the corresponding routes. Use the local registration and token
commands under `scripts/` to create a development credential.

For `POST /api/v1/emails/send`, submit a template name, a recipient, and an
opaque idempotency key unique to the caller and product. Keep secrets and personal
data out of the key. Bulk submission takes a list
of the same objects under `emails`. HTTP 202 confirms a durable queue record.
The worker records provider acceptance separately from confirmed delivery.
The worker emits structured JSON to stderr at the configured `LOG_LEVEL`
(`DEBUG`, `INFO`, `WARNING`, `ERROR`, or `CRITICAL`). Logs correlate processing, delivery
failures and retry decisions by email UUID. Domain allowlist failures include the
blocked domain, and provider failures may include the numeric HTTP status and a
recognized provider or SMTP code. See [Worker logs and delivery diagnostics](README.md#worker-logs-and-delivery-diagnostics).

Apply Alembic revision `0006_email_failure_metadata` before restarting the API and worker.
It adds nullable diagnostic fields to attempts and email status rows. The status reads expose
the latest failure only to the same service and product with `email:read`. Historical rows
can return `failure: null`.

```json
{
  "success": true,
  "code": "EMAIL_QUEUED",
  "message": "Email queued successfully.",
  "data": {
    "email_id": "550e8400-e29b-41d4-a716-446655440000",
    "status": "queued",
    "priority": "normal",
    "attempt_count": 0,
    "created_at": "2026-12-13T00:00:00Z",
    "scheduled_at": null
  }
}
```

Use `GET /api/v1/emails/{email_id}` to read status and `GET /api/v1/emails` to
page through the caller's history with `limit` and `cursor`. Pending emails can
be cancelled, and an eligible retry can be moved forward while its encrypted
payload is available. Use the signed token for the intended product. The
`GET /api/v1/templates` and `POST /api/v1/templates/preview` routes expose each
product's versioned catalog. Set the `LOGSBEE_BRAND_*` or `DOCSBEE_BRAND_*`
settings to use an approved name, color and HTTPS logo URL.

### Provider delivery

Set `EMAIL_FAILOVER_ENABLED=true` and list fallback providers in
`EMAIL_FAILOVER_PROVIDERS` in order of preference. The worker and provider status
endpoint omit optional HTTP backups whose API credentials are missing. The primary
provider still requires its own credentials. The circuit breaker uses
`EMAIL_PROVIDER_FAILURE_THRESHOLD` and `EMAIL_PROVIDER_COOLDOWN_SECONDS`.
Failover consumes the same attempt budget as a retry. A timeout or unknown
provider response ends in `delivery_unknown` until a trusted event confirms it.
Idempotency prevents duplicate queue requests within a caller and product. An
external provider may accept an email before its reply is lost, so end-to-end
exactly-once delivery cannot be guaranteed.
The `provider:read` permission grants access to `/api/v1/providers/status`
and `/api/v1/providers/usage`. Usage is scoped to the signed product and client.

Configure callbacks to `/api/v1/webhooks/{provider}` over HTTPS. Use
`MAILJET_WEBHOOK_USERNAME` and `MAILJET_WEBHOOK_PASSWORD` with
[Mailjet Basic authentication](https://dev.mailjet.com/docs/email-api/webhooks/webhooks-overview),
`BREVO_WEBHOOK_TOKEN` with
[Brevo Bearer authentication](https://developers.brevo.com/docs/secured-webhooks),
and `RESEND_WEBHOOK_SECRET` for
[Resend signed callbacks](https://resend.com/changelog/managing-webhooks-via-api).
SMTP acceptance has no delivery callback here. Verify transport and delivery behavior with the
provider before enabling production failover.

#### Provider verification status

| Provider | Live evidence | Local verification |
| --- | --- | --- |
| Gmail SMTP | SMTP accepted the authorized welcome email. The recipient confirmed inbox receipt. | SMTP connection reuse and failure classification tested. |
| Mailjet | Accepted and reported `sent` for one authorized email. The recipient confirmed inbox receipt. Live callback verification is deferred. | Basic-authenticated callback, attempt reconciliation and replay rejection tested. |
| Brevo | Deferred while the API key is unavailable. | Adapter and Bearer-authenticated delivery callback tested with fixtures. |
| Resend | Deferred while the API key is unavailable. | Adapter, signed callback, tamper and expiry rejection, replay protection and suppression tested with fixtures. |

Brevo and Resend become eligible as backups once their API keys are configured
and failover is enabled. The primary provider remains selected through `EMAIL_PROVIDER`.
Keep API keys and webhook secrets in an ignored environment profile or secret store.
[Provider setup and final verification report](DEVELOPMENT_HANDOFF.md#final-implementation-and-verification-report)

### Service credential rotation

Use `python -m scripts.manage_service_credentials add-key SERVICE KEY_ID PUBLIC_KEY_PEM`
with the project interpreter. Switch the calling service to sign with the new key ID, then use
`revoke-key SERVICE OLD_KEY_ID` after older tokens have expired. The `activate` and
`deactivate` actions take the service name. The database is checked on each authenticated request
so disabling a service or revoking a key is effective even when the public key was cached.

### Encryption rotation and retention

Keep `EMAIL_INDEX_KEY` stable across rotations. For an existing install, initialize it
to the original `EMAIL_ENCRYPTION_KEY` value so earlier idempotency and suppression
entries still match. Put the new AES key in `EMAIL_ENCRYPTION_ROTATION_KEYS` as
`2:<base64-key>`, then set `EMAIL_ENCRYPTION_ACTIVE_KEY_ID=2` for the API and worker.
Keep older encryption keys until no stored payload uses those IDs.

```powershell
.\.venv\Scripts\python.exe -m app.jobs.email_maintenance rotate
.\.venv\Scripts\python.exe -m app.jobs.email_maintenance cleanup
```

Both commands run in dry mode by default. Set `EMAIL_MAINTENANCE_ENABLED=true` and
add `--apply` to write one batch. Repeat rotation after workers finish their in-flight attempts
until no previous ciphertext remains. Cleanup expires queued payloads and removes completed
metadata after the configured retention period, 90 days by default. A database advisory lock
prevents simultaneous runs. Schedule cleanup independently of the email worker.
Choose the cadence in your scheduler. Each invocation processes one bounded
batch. Unresolved `delivery_unknown` rows remain available for reconciliation.

The handoff records verification and the remaining work.
[Development handoff](DEVELOPMENT_HANDOFF.md)

## Local SMTP smoke test

Start a local SMTP sink with `docker compose up -d mailpit` or use an existing one.
Keep the worker configured for development and set these values in the ignored
`.env` or development override file:

```dotenv
EMAIL_PROVIDER=smtp
EMAIL_FAILOVER_ENABLED=false
EMAIL_ALLOWED_RECIPIENT_DOMAINS=example.com
SMTP_HOST=127.0.0.1
SMTP_PORT=1025
SMTP_SECURITY=none
SMTP_USERNAME=
SMTP_PASSWORD=
SMTP_FROM_EMAIL=no-reply@example.test
```

Start the API and worker in separate shells. Register a service in development
and save its private key outside the repository. The registration command
prints only the key ID and the file location.

```powershell
$localKey = Join-Path $env:LOCALAPPDATA 'LogsBee\EmailService\local-client.pem'
.\.venv\Scripts\python.exe -m scripts.register_service_client --service-name local-client --issuer local-client --product logsbee --permission email:send --permission email:read --private-key-path $localKey
$serviceToken = .\.venv\Scripts\python.exe -m scripts.create_service_token --private-key-path $localKey --key-id '<registered-key-id>' --issuer local-client --subject local-client --product logsbee --permission email:send --permission email:read
$body = @{
    recipient = 'mailbox@example.com'
    idempotency_key = 'mailpit-smoke-001'
    template_name = 'welcome'
} | ConvertTo-Json
$result = Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:8090/api/v1/emails/send' -Headers @{Authorization="Bearer $serviceToken"} -ContentType 'application/json' -Body $body
$emailId = $result.data.email_id
Invoke-RestMethod -Uri "http://127.0.0.1:8090/api/v1/emails/$emailId" -Headers @{Authorization="Bearer $serviceToken"}
```

Open Mailpit at `http://127.0.0.1:8025`. The recorded SMTP status is `accepted` after
the server accepts the message. Use a new idempotency key for a new message.
For a real SMTP account, use the provider's host, port, verified TLS, and actual sender,
with a development recipient allowlist. Gmail SMTP uses `smtp.gmail.com` on port `587`
with `SMTP_SECURITY=starttls` and an app password when the account permits it. Save the
app password without the display spaces. The handoff includes the exact local settings
for [Gmail setup and the first live test](DEVELOPMENT_HANDOFF.md#gmail-setup-and-first-live-test).
Google documents the [SMTP settings](https://support.google.com/mail/answer/7104828)
and [app-password requirements](https://support.google.com/mail/answer/185833).
Keep SPF, DKIM, and DMARC configured through the chosen provider before sending mail
outside a local sink.

## Verification and monitoring

```powershell
.\.venv\Scripts\python.exe -m pytest -q --require-postgres -m "not performance" --cov=app --cov-report=term
.\.venv\Scripts\python.exe -m ruff format --check .
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m mypy app scripts main.py
.\.venv\Scripts\python.exe -m pip_audit --local --progress-spinner off
```

The GitHub Actions verification workflow runs formatting, lint, typing, migrations,
schema drift checks, the non-performance PostgreSQL suite with coverage, and an
installed dependency audit. Hosted verification passed for the feature branch in
draft pull request #1. [Branch publication and Actions verification](DEVELOPMENT_HANDOFF.md#publication-and-hosted-verification)

`--require-postgres` fails the suite if the test database is missing. `/health` reports process
liveness. `/ready` checks PostgreSQL and the queue schema. A service token with `metrics:read`
can scrape `/metrics`. Enable `PERFORMANCE_TIMING_ENABLED` for logging with request IDs and
timing fields. The request IDs are also returned in the `X-Request-ID` response header.
The measured load results and known bottlenecks are in the development handoff.

### Performance baseline

Further performance optimization is paused. The existing targets remain API submission
and status p95 below 100 ms, durable queue insertion below 50 ms, idle worker activation
below 100 ms, and provider acceptance typically within 1–3 seconds. The local burst
baseline exceeded both API targets and the queue target under load. Controlled idle
wake-up met its target, with slower results under congestion. Single-message Gmail
and Mailjet acceptance took 4.236 s and 1.106 s respectively.

Benchmark commands for an approved representative environment are retained below.

```powershell
.\.venv\Scripts\python.exe -m pytest -q --require-postgres -m performance -s
.\.venv\Scripts\python.exe -m scripts.performance_benchmark --workloads single,burst --repeat 3
.\.venv\Scripts\python.exe -m scripts.performance_benchmark --workloads sustained --temperatures warm --concurrency 50 --arrival-rate 25 --sustained-requests 120
```

The authenticated `/metrics` endpoint also exposes process-local SQLAlchemy pool size,
checked-out, checked-in, overflow, checkout, checkin and timeout metrics. Database statement
histograms use fixed operation categories (`service_rate_limit`, `service_authentication`,
`email_queue`, provider/worker table groups, and `other`); SQL text, bound values, service IDs,
recipients and credentials are never metric labels. Operation histograms separately report
service lookup, token verification, rate-limit update/commit, queue insertion and queue commit.
Pool gauges describe this API process only. Statement duration starts after pool checkout; the
surrounding authenticated operation duration includes connection acquisition and statement work.
The per-service rate limiter reserves short PostgreSQL-backed allowance leases, up to sixteen
permits per process based on concurrent local demand. Reservations are committed before a
process can use them, so the sum reserved across processes cannot exceed the configured cap.
An unused lease after a process restart can conservatively reduce remaining capacity until the
current UTC minute ends; this favors a strict cap over accidentally allowing extra requests.

`scripts.performance_benchmark` runs independent `/send`, status and `/bulk` workloads through
loopback Uvicorn with the application pool. It migrates a generated schema in the approved local
`logsbee_email_test` database and drops that schema at the end. Each case uses a fresh process
and synthetic service identity, and the measured requests plus warmup must fit the configured
per-service minute allowance. The separate PostgreSQL tests exercise rate-limit enforcement.
The benchmark runs without a worker or external provider.

A single case measures one request. A burst releases all requests together. A sustained case
paces requests at the requested arrival rate and includes time spent waiting for a client slot.
Cold cases start with an already-ready API and measure its first authenticated workload.
Warm cases first complete one untimed request for the same operation. The default runs cold
and warm single requests and bursts at 10, 50 and 100 concurrent requests, three times each.
Use `--operations`, `--temperatures`, and `--bulk-size` to narrow the comparison.

The JSON lines report successful p50, p95 and p99, successful-request throughput, all HTTP
outcomes and the last client transport phase for any error. A case with an unexpected outcome
is invalid and causes a nonzero exit. `--no-keepalive` can isolate client connection reuse.
Database probes report actual pool queue wait separately from connection establishment, total
acquisition, connection hold, transaction lifetime and commit. PostgreSQL samples are limited
to the case's backends and retain aggregate wait event counts. Package versions, platform and
selected PostgreSQL settings accompany every run.
Use both `--pool-size` and `--max-overflow` to compare a smaller or differently split pool
in benchmark processes only. The options cap the combined capacity at the application's
30-connection maximum.
Bulk persistence prepares and encrypts each item independently, inserts new items in one
multi-row PostgreSQL statement, resolves idempotent replays in a batch lookup, and commits the
request once. A 10-item batch still returns 202 only after the transaction commits; provider
delivery remains outside the request transaction.

For database failures, run the guarded `development check` or `test check` command and
check role grants and URL encoding. If the worker cannot decrypt a payload, check that its
key ring matches the API and run a rotation dry run. If all provider circuits are open, inspect
`/api/v1/providers/status` with the `provider:read` permission and verify provider availability
before turning on a fallback.

