<div align="center">

# LogsBee Email Service

**One email service. Multiple products. Reliable delivery.**

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white) ![FastAPI](https://img.shields.io/badge/FastAPI-API-009688?logo=fastapi&logoColor=white) ![PostgreSQL](https://img.shields.io/badge/PostgreSQL-14%2B-4169E1?logo=postgresql&logoColor=white)

A standalone email API with an encrypted PostgreSQL queue and an independent delivery worker.

[Installation](#installation) · [How it works](#how-it-works) · [First email](#send-your-first-email) · [API](#api-reference) · [Testing](#testing)

</div>

## Features

| Delivery | Security & reliability |
| --- | --- |
| Single, bulk and scheduled emails | RS256 service authentication |
| 22 product-specific templates | AES-256-GCM payload encryption |
| Priority-based background processing | Idempotency and rate limiting |
| SMTP, Mailjet, Brevo and Resend | Retries, failover and delivery tracking |

## Installation

**Requirements:** Python 3.12, PostgreSQL 14+ and optionally Docker for Mailpit.

### 1. Set up Python

Open a terminal in the repository root. Ensure Python 3.12 is selected.

**Windows — PowerShell**

```powershell
python -m venv .venv                     # Create an isolated Python environment
.\.venv\Scripts\Activate.ps1             # Activate the environment
python -m pip install -r requirements-dev.txt  # Install project and testing dependencies
if (-not (Test-Path .env)) { Copy-Item .env.example .env } # Create local configuration if missing
```

**Linux**

```bash
python3.12 -m venv .venv                  # Create the Python environment
source .venv/bin/activate                # Activate the environment
python -m pip install -r requirements-dev.txt  # Install dependencies
test -e .env || cp .env.example .env      # Create local configuration if missing
```

Activate `.venv` in every new terminal before running Python commands.

### 2. Configure the database

Create or reuse these local PostgreSQL databases using DBeaver, pgAdmin or your preferred database tool.

| Database | Purpose |
| --- | --- |
| `logsbee_email` | Development and manual testing |
| `logsbee_email_test` | Isolated automated testing |

Use existing database credentials with permission to create tables and indexes. The test account also needs permission to create temporary schemas.

In the root `.env`, configure:

```dotenv
DATABASE_URL=postgresql+psycopg://<user>:<password>@127.0.0.1:5432/logsbee_email
```

Copy `env/.env.test.example` to `env/.env.test` if missing, then configure `TEST_DATABASE_URL` using the same URL format and the `logsbee_email_test` database name. URL-encode reserved characters in passwords.

### 3. Configure encryption and email delivery

For a **new installation only**, generate a 32-byte encryption key:

```bash
python -c "import secrets; print(secrets.token_urlsafe(32) + '=')"
```

Save the output as `EMAIL_ENCRYPTION_KEY` in `.env`. Never overwrite an existing key without rotation.

Choose your provider using `EMAIL_PROVIDER` and configure its credentials as described in [Email providers](#email-providers). For safe local testing, use the Mailpit configuration in [First email](#send-your-first-email) before starting the worker.

> [!IMPORTANT]
> Never commit real environment files, API keys or private signing keys. Process variables override the selected environment profile, which overrides the root `.env`. Development is the default profile.

### 4. Apply database migrations

```bash
python -m scripts.local_database development upgrade  # Validate and migrate the development database
python -m scripts.local_database test upgrade         # Validate and migrate the test database
```

### 5. Start the service

Open two terminals with the virtual environment activated.

**Terminal 1 — API**

```bash
python -m uvicorn main:app --host 127.0.0.1 --port 8090 --loop app.core.event_loop:create_event_loop
```

Starts the HTTP API on port **8090** and accepts email requests.

**Terminal 2 — Worker**

```bash
python -m app.workers.email_worker
```

### Worker logs and delivery diagnostics

The worker writes JSON events to stderr. Set `LOG_LEVEL` to `DEBUG`, `INFO` (default),
`WARNING`, `ERROR`, or `CRITICAL`. `INFO` includes startup, graceful shutdown, processing,
provider acceptance, retry scheduling, expiration, and circuit transitions. Failures include
the email UUID and a stable failure code when available. Idle polling stays quiet.

For a failed OTP, look for its email UUID and `failure_code`. For example, a worker
configured with `EMAIL_ALLOWED_RECIPIENT_DOMAINS=gmail.com` rejects an `example.com`
recipient before making a provider request. It emits a record such as the following.

```json
{
  "timestamp": "2026-12-15T12:00:00+00:00",
  "level": "WARNING",
  "event": "email_recipient_domain_rejected",
  "email_id": "550e8400-e29b-41d4-a716-446655440000",
  "failure_code": "recipient_domain_blocked",
  "failure_kind": "permanent",
  "detail": "Recipient domain is excluded by the worker's recipient allowlist.",
  "provider": "mailjet",
  "recipient_domain": "example.com"
}
```

`GET /api/v1/emails/{email_id}` and `GET /api/v1/emails` expose the latest safe
`failure` for the owning service and product. Both require `email:read`. The object
contains `code`, `detail`, and optional `provider_http_status` and `provider_code`.
Codes identify conditions such as blocked or suppressed recipients, provider
authentication errors, rate limits, network errors, timeouts, and expired delivery
windows. Logs and status responses exclude full addresses, credentials, OTPs, message
content, attachments, and raw provider errors. An ambiguous result can reach
`delivery_unknown`, where it awaits reconciliation and is ineligible for retries.
Template rendering failures appear in the API log as `email_template_rendering_failed`
because rendering takes place before queue acceptance.

Apply `python -m alembic upgrade head` before starting the updated API or worker.
Revision `0006_email_failure_metadata` adds nullable diagnostic columns to
`queued_emails` and `email_attempts`. Existing records can return `failure: null`.
Send and bulk submission keep the original queue-acceptance response shape.

Starts the background process that sends queued emails. Both processes must use the same database and encryption key ring.

| Open in browser | Purpose |
| --- | --- |
| [Swagger UI](http://127.0.0.1:8090/docs) | Explore and test endpoints |
| [Health](http://127.0.0.1:8090/health) | Check API liveness |
| [Readiness](http://127.0.0.1:8090/ready) | Check database and queue schema |

## How it works

The calling application decides **what to send and when**. The email service validates, stores and delivers the request independently.

```mermaid
flowchart TD
    A[LogsBee / DocsBee] --> B[Email API]
    B --> C[(PostgreSQL queue)]
    C --> D[Email worker]
    D --> E[Email provider]
    E --> F[Recipient inbox]
```

### Email delivery workflow

1. **Request:** The calling service submits a recipient, template and unique idempotency key.
2. **Validate:** The API verifies authentication, permissions and request data.
3. **Queue:** The rendered email is encrypted and committed to PostgreSQL. The API returns HTTP `202`.
4. **Deliver:** The worker claims eligible emails by priority and schedule, then calls the provider.
5. **Track:** The service records acceptance, retries confirmed temporary failures and reconciles trusted delivery callbacks.
6. **Clean up:** Sensitive payloads are removed when appropriate; non-sensitive history is retained for 90 days by default.

```mermaid
flowchart TD
    A[Queued] --> B[Processing]
    B --> C[Accepted]
    B --> D[Retrying]
    D --> B
    B --> E[Failed or unknown]
    C --> F[Delivery confirmed by callback]
```

> HTTP 202 confirms durable queuing, not delivery. Provider acceptance is not proof of inbox receipt. Uncertain outcomes are not blindly retried; exactly-once external delivery cannot be guaranteed.

## Send your first email

### 1. Use a safe local inbox

```bash
docker compose up -d mailpit  # Start a local SMTP sink without sending real email
```

Set these development values and restart the API and worker if already running:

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

Unencrypted SMTP without authentication is for the local sink only.

### 2. Create a service token

Run once in PowerShell to register a local client and store its private key outside the repository:

```powershell
$localKey = Join-Path $env:LOCALAPPDATA 'LogsBee\EmailService\local-client.pem'
python -m scripts.register_service_client --service-name local-client --issuer local-client --product logsbee --permission email:send --permission email:read --private-key-path $localKey
```

Generate a short-lived RS256 token using the key ID returned by registration:

```powershell
$serviceToken = python -m scripts.create_service_token --private-key-path $localKey --key-id '<registered-key-id>' --issuer local-client --subject local-client --product logsbee --permission email:send --permission email:read
```

### 3. Test through Swagger

Open [Swagger UI](http://127.0.0.1:8090/docs), authorize using the generated token and execute `POST /api/v1/emails/send` with:

```json
{
  "recipient": "mailbox@example.com",
  "template_name": "welcome",
  "idempotency_key": "local-welcome-001"
}
```

Expect HTTP `202` and an email ID. Use `GET /api/v1/emails/{email_id}` to check the status, then open [Mailpit](http://127.0.0.1:8025) to view the email. The SMTP status should become `accepted`.

Use a new idempotency key for a new message; reuse it when retrying the same request. Generate a fresh token when it expires.

## Email providers

| Provider | Required credentials | Live verification |
| --- | --- | --- |
| Gmail SMTP (`smtp`) | `SMTP_USERNAME`, `SMTP_PASSWORD` | Inbox confirmed |
| Mailjet (`mailjet`) | `MAILJET_API_KEY`, `MAILJET_API_SECRET` | Inbox confirmed |
| Brevo (`brevo`) | `BREVO_API_KEY` | Deferred |
| Resend (`resend`) | `RESEND_API_KEY` | Deferred |

Set `SMTP_FROM_EMAIL` and `SMTP_FROM_NAME` for the authorized sender. For Gmail, use `smtp.gmail.com`, port `587`, `SMTP_SECURITY=starttls` and an app password without spaces. SMTP authentication requires TLS.

Optional failover is controlled by `EMAIL_FAILOVER_ENABLED` and `EMAIL_FAILOVER_PROVIDERS`. Missing optional provider credentials are skipped. Failover is limited to safe, confirmed retryable failures and shares the retry budget.

## API reference

| Method | Endpoint (prefix `/api/v1`) | Purpose |
| --- | --- | --- |
| POST | `/emails/send` | Queue one email |
| POST | `/emails/bulk` | Queue multiple emails |
| GET | `/emails` | Paginated history |
| GET | `/emails/{email_id}` | Check status |
| GET | `/templates` | List product templates |
| POST | `/templates/preview` | Preview a template |
| GET | `/providers/status` | Provider availability |
| GET | `/providers/usage` | Provider usage |
| POST | `/webhooks/{provider}` | Authenticated callbacks |

See Swagger for full schemas, permissions, retry and cancellation operations. The authenticated `/metrics` endpoint exposes Prometheus metrics.

## Testing

Run against the dedicated local test database. Automated tests use mock delivery with failover disabled.

```bash
python -m pytest -q --require-postgres -m "not performance" --cov=app --cov-report=term
```

Runs regression tests with coverage and requires PostgreSQL integration testing.

```bash
python -m ruff check .                    # Check code quality
python -m ruff format --check .           # Verify formatting
python -m mypy app scripts main.py        # Check Python types
python -m pip_audit --local --progress-spinner off  # Audit installed dependencies
```

**Latest reported verification:** 72 non-performance tests passed, 84% coverage, hosted CI passed and no known dependency vulnerabilities found.

## Maintenance

```bash
python -m app.jobs.email_maintenance cleanup  # Preview expiry and retention cleanup
python -m app.jobs.email_maintenance rotate   # Preview encryption key rotation
```

Both commands are dry runs by default. Applying changes requires `EMAIL_MAINTENANCE_ENABLED=true` and `--apply`. Keep `EMAIL_INDEX_KEY` stable during rotation. Configure the new key in `EMAIL_ENCRYPTION_ROTATION_KEYS` and select its ID with `EMAIL_ENCRYPTION_ACTIVE_KEY_ID` in both API and worker. Retain old keys until no payload needs them.

## Optional embedded worker deployment

The recommended production layout is a web API plus a separate background worker.
For a constrained or testing deployment, the API can instead own the same asynchronous
worker in its FastAPI lifespan. No separate compute instance or database is required.
Set `EMAIL_EMBEDDED_WORKER_ENABLED=true` in the API environment, keeping the existing
database, encryption keys, TLS and provider credentials. Keep the Uvicorn command and set
`WEB_CONCURRENCY=1` (or explicitly use `--workers 1`) to run **one** Uvicorn process per
instance, without `--reload`. The setting
defaults to `false`; a dedicated `python -m app.workers.email_worker` process requires
it to be `false` as well. Do not deploy both modes simultaneously; turn off the embedded
worker before starting a dedicated worker, and stop a dedicated worker before enabling
the embedded one. PostgreSQL locking, retries and provider policies are unchanged.

Embedded startup fails safely if the worker cannot initialize. `/health` still checks
the HTTP process; `/ready` additionally requires a running embedded task with a recent
successful worker heartbeat and available queue maintenance/claim operations. It returns
503 until that worker is ready or if it fails. The existing authenticated `/metrics`
reports worker heartbeats in either deployment mode. A failed task is logged without
payloads or exceptions; configure Render's health-check path to `/ready` to surface the
failure and let the host manage unhealthy instances. The dedicated layout keeps its
existing database-only `/ready` behavior.

On shutdown the embedded worker stops claiming new emails, waits up to 20 seconds before
cancelling unfinished tasks, joins them, closes its providers, and lets the API dispose
the shared database pool. The existing queue lease recovery handles interrupted attempts
without blindly resending an email that might have been accepted. There is no schema
migration for this setting.

Render free web services can spin down when idle: an embedded worker also stops until the
service wakes, so delayed retries, scheduled email and expired OTPs remain possible.
Use an always-on paid deployment for reliable production delivery.

## Production readiness

Local development and hosted CI are verified. Production deployment and product integration remain pending.

- Configure production database, keys, sender domain, SPF, DKIM and DMARC.
- Deploy API and worker separately; schedule maintenance and configure monitoring.
- Verify live HTTPS webhooks and revisit unmet concurrent-load performance targets.
- Brevo and Resend live tests remain deferred; their adapters have local test coverage.

### Render private PostgreSQL TLS

Production defaults to `sslmode=verify-full` and `DATABASE_ALLOW_RENDER_PRIVATE_TLS=false`.
Render's [internal PostgreSQL connections](https://render.com/docs/postgresql-creating-connecting#ssl-modes-for-internal-connections)
use self-signed certificates, so `verify-full` is not supported on that endpoint.
For an API, worker and database in the same Render account and region, explicitly opt in
using the database's **Internal Database URL**. In the Render secret environment for both
services (and the migration process), set:

```dotenv
APP_ENVIRONMENT=production
DATABASE_ALLOW_RENDER_PRIVATE_TLS=true
DATABASE_URL=postgresql+psycopg://<role>:<encoded-password>@<internal-dpg-host>:5432/logsbee_email?sslmode=require
```

Use the actual short `dpg-...-a`-style hostname from Render, not the public FQDN or an IP.
Keep only the `sslmode=require` query option; remove `sslrootcert=system` and unset
`PGHOSTADDR`, `PGSERVICE`, `PGSSLROOTCERT` and any non-default `PGPORT` override.
This exception requires TLS and does not permit plaintext fallback, but it does **not**
authenticate the database server certificate. The hostname check prevents accidental use of
the public endpoint; it does not prove that DNS or the network is trusted. Keep the database
private and enable this exception only in the intended Render private network.

For external connections or any other database host, retain the default flag `false` and
`sslmode=verify-full` with a trusted CA. Never use the private exception to troubleshoot a
public endpoint. No schema change is needed for the TLS setting itself; use the existing
migration and health-check procedures.

---

<div align="center">LogsBee Email Service · Built for LogsBee products</div>

## LogsBee User and DocsBee callers

Register each caller separately with the existing registration command. The issuer and subject must match the chosen service name, and the audience is the default `logsbee-email-service`. Grant only `email:send`.

| Suggested service name | Product | Key ID example |
| --- | --- | --- |
| `logsbee-user` | `logsbee` | `identity-email-key` |
| `docsbee-backend` | `docsbee` | `docsbee-email-key` |

Use a different RSA private PEM for each caller. Run `python -m scripts.register_service_client --help` for local identity registration. The existing add-key action accepts a public PEM for rotation. Rotate using the existing key lifecycle commands and restart callers after updating their mounted signing key and ID. Use HTTPS for production connections and preserve the existing encryption and idempotency index keys.

The caller submits to `POST /api/v1/emails/send`. HTTP 202 confirms durable queue acceptance. Identity submits codes using critical priority and the exact caller expiry. DocsBee `payment_receipt` requires `variables.receipt_number` and a matching `attachment` with `filename` and `content_base64`. The service accepts a single PDF up to 256 KiB for that template, encrypts it in the existing queue and sends it through the configured provider. Keep the HTTP body limit large enough for the base64 envelope. Deploy the compatible API and worker before enabling external mode on callers. Keep the compatible worker running while receipts remain queued. Use the existing local worker or Mailpit instructions to test without sending live email.
