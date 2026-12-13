# LogsBee Email Service — Complete Development Instructions

## 1. Project objective

Develop a standalone, production-ready, reusable email microservice named `logsbee-email-service` for the LogsBee ecosystem.

This service will eventually handle email delivery for:

- `logsbee-user`
- `logsbee-voicedocs-backend` (will be renamed to `DocsBee-Backend` in the future)
- Other future LogsBee products.

For now, develop only `logsbee-email-service`. Do not integrate with or modify any existing backend repositories.

The complete technical implementation plan is approved. Begin development.

## 2. Mandatory development instructions

- Inspect the current repository and development environment before starting.
- Create and work on a separate feature branch named `feature/email-service`.
- Do not merge into main.
- Do not deploy to production.
- Do not modify any existing LogsBee services.
- Do not implement an administration frontend.
- Implement functionality incrementally.
- Run automated tests after every implementation phase.
- Fix identified issues before proceeding to the next phase.
- Maintain security, performance, reliability and maintainability throughout development.
- Do not expose credentials or sensitive information.
- Do not delete or modify existing databases or unrelated data.
- Report any blockers, assumptions or deviations from the approved requirements.

## 3. Virtual environment — mandatory

Before installing any Python requirements:

1. Check the installed Python version.
2. Use Python 3.12.
3. Create a virtual environment named `.venv`.
4. Activate the virtual environment.
5. Verify that Python and pip are running from `.venv`.
6. Only then install requirements.

For Windows PowerShell:

```powershell
python --version
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -c "import sys; print(sys.executable)"
python -m pip --version
python -m pip install --upgrade pip
```

Always use `python -m pip` for installing dependencies.

Never install project dependencies globally. If shell sessions do not preserve virtual environment activation, explicitly use the virtual environment's Python executable.

Exclude `.venv` from Git.

## 4. Technology stack

Use the following technologies:

- Python 3.12
- FastAPI
- PostgreSQL
- SQLAlchemy 2.x
- Alembic
- Pydantic
- Pydantic Settings
- HTTPX
- Jinja2
- Psycopg
- PyJWT with cryptography support
- AES-256-GCM encryption
- Pytest
- Ruff
- mypy
- Prometheus-compatible metrics
- GitHub Actions

Use asynchronous I/O wherever appropriate.

Do not introduce Redis, Celery, RabbitMQ, Kafka or unnecessary infrastructure.

Docker may be used optionally for PostgreSQL and Mailpit during development. Do not make Docker mandatory.

## 5. Naming conventions — mandatory everywhere

Use simple, meaningful, descriptive and consistent naming conventions throughout the entire project.

Every name must clearly describe its purpose.

Apply this requirement to:

- File names
- Folder names
- Class names
- Method names
- Function names
- Variable names
- Database table names
- Database column names
- Database indexes
- Database constraints
- Alembic migrations
- API endpoints
- Pydantic schemas
- Environment variables
- Feature names
- Test files
- Test methods
- Git branches
- Git commits
- Error codes
- Log events
- CRON jobs
- Worker processes

Follow standard Python naming conventions:

- Classes: PascalCase
- Functions and methods: snake_case
- Variables: snake_case
- Constants: UPPER_SNAKE_CASE
- Files and folders: snake_case
- Environment variables: UPPER_SNAKE_CASE
- Database tables: descriptive plural snake_case
- Database columns: descriptive snake_case
- API URL segments: lowercase kebab-case where multiple words are needed

Examples:

- `EmailService`
- `EmailWorker`
- `EmailProvider`
- `TemplateService`
- `QueueService`
- `send_email()`
- `queue_email()`
- `retry_email()`
- `get_email_status()`
- `process_pending_emails()`
- `delete_expired_logs()`
- `email_service.py`
- `email_worker.py`
- `email_status.py`
- `email_attempts`
- `service_clients`
- `EMAIL_WORKER_CONCURRENCY`
- `EMAIL_QUEUED`

Avoid unclear abbreviations, generic names, unnecessarily long names, misleading names and unnecessary abstraction.

Do not create classes or methods with names such as `Manager`, `Handler`, `Helper`, `Processor`, `Utils` or `Common` unless their specific responsibility is clearly identified.

Follow these naming conventions consistently throughout development.

## 6. Project structure

Use a clean, modular project structure similar to:

```text
logsbee-email-service/
├── app/
│   ├── api/
│   ├── core/
│   ├── database/
│   ├── models/
│   ├── schemas/
│   ├── services/
│   ├── providers/
│   │   ├── base.py
│   │   ├── mailjet.py
│   │   ├── brevo.py
│   │   ├── resend.py
│   │   ├── smtp.py
│   │   └── mock.py
│   ├── workers/
│   │   └── email_worker.py
│   ├── jobs/
│   └── templates/
│       ├── logsbee/
│       ├── docsbee/
│       └── shared/
├── alembic/
├── tests/
├── scripts/
├── env/
│   ├── .env.development
│   ├── .env.development.example
│   ├── .env.production
│   └── .env.production.example
├── .github/
│   └── workflows/
├── .env
├── .env.example
├── .gitignore
├── alembic.ini
├── pyproject.toml
├── requirements.txt
├── requirements-dev.txt
├── docker-compose.yml
├── main.py
├── DEVELOPMENT_HANDOFF.md
└── README.md
```

Adjust the structure when technically necessary, while maintaining simple naming and clear separation of responsibilities.

Avoid overengineering.

## 7. Application architecture

Use the following architecture:

```text
Calling Backend
      |
Signed JWT Service Token
      |
FastAPI Email API
      |
PostgreSQL Email Queue
      |
Separate Email Worker Process
      |
Configured Email Provider
      |
Recipient
```

The API must validate the request, persist the email request and return a response without waiting for the email provider.

Actual email delivery must happen in a separate worker process.

Use:

- Local API port: `8090`
- PostgreSQL database: `logsbee_email`

The worker must not require a separate HTTP port.

The email service must not access the databases of other LogsBee products.

## 8. Email providers

Implement the following providers:

- Mailjet
- Brevo
- Resend
- SMTP
- Mock provider for automated testing

Create a common email provider interface so additional providers can be implemented later without changing the core email service.

Provider selection must be configurable through `.env`.

Example:

```dotenv
EMAIL_PROVIDER=smtp
EMAIL_FAILOVER_ENABLED=false
EMAIL_FAILOVER_PROVIDERS=mailjet,brevo,resend
```

Implement:

- Provider-specific authentication.
- Provider-specific request and response handling.
- Connection reuse.
- Configurable timeouts.
- Provider error classification.
- Provider rate limiting.
- Provider usage tracking.
- Provider health tracking.
- Circuit breaker.
- Automatic failover configurable through `.env`.

Automatic failover must occur only when it is safe.

Do not automatically switch providers after an ambiguous timeout if the original provider may already have accepted the email.

Prevent duplicate email delivery wherever technically possible.

Document the limitations of exactly-once delivery with external providers.

Do not hardcode provider credentials.

## 9. Local SMTP testing

Use SMTP as the default email provider for local manual testing.

Support:

- Gmail SMTP.
- Custom SMTP servers.
- Mailpit through SMTP as an optional local testing tool.

Use the mock provider for automated tests so tests do not require external network access or send real emails.

Example development configuration:

```dotenv
EMAIL_PROVIDER=smtp
EMAIL_FAILOVER_ENABLED=false

SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USERNAME=
SMTP_PASSWORD=
SMTP_SECURITY=starttls
SMTP_FROM_EMAIL=
SMTP_FROM_NAME=LogsBee
```

Do not hardcode actual credentials.

Support configurable recipient allowlists to prevent accidental email delivery during development.

Disable provider failover in local development by default.

## 10. PostgreSQL database

Use PostgreSQL and Alembic migrations.

Create appropriately designed tables

Additional tables may be created only when necessary.

Implement:

- UUID primary keys where appropriate.
- Foreign keys.
- Unique constraints.
- Database indexes.
- Idempotency constraints.
- Timezone-aware timestamps.
- Efficient pagination.
- Database connection pooling.
- Transaction management.
- Concurrency-safe queue processing.
- Appropriate database-level validation.

Use UTC internally.

Use 10 records per page by default for paginated APIs.

Do not use destructive migrations unnecessarily.

## 11. Service-to-service authentication

Implement signed JWT service authentication.

Approved configuration:

- Algorithm: RS256
- Default token validity: 5 minutes
- Separate signing credentials for each calling backend
- Public-key verification by the email service
- Private keys remain with the calling services

Implement validation for:

- JWT signature
- Issuer
- Audience
- Subject
- Expiration
- Issued-at time
- Not-before time when present
- Key ID
- Authorized service
- Authorized product
- Authorized permissions and scopes

Implement:

- Service activation and deactivation.
- Service credential revocation.
- Public-key rotation.
- Safe public-key caching.
- Configurable token lifetime and clock tolerance.
- Strict algorithm allowlisting.
- Rate limiting per service.

Do not reuse user login JWTs for service authentication.

Do not require a network call to another authentication service for every email request.

Provide local scripts or commands to register test service clients, generate RSA keys and create test JWTs.

Never commit private keys.

## 12. Email queue and worker

Implement a durable PostgreSQL-based email queue.

Use:

- PostgreSQL `LISTEN/NOTIFY` for immediate worker activation.
- Periodic fallback polling.
- `FOR UPDATE SKIP LOCKED` for concurrency-safe queue claiming.
- Separate worker process.
- Configurable concurrency.

Default configuration:

```dotenv
EMAIL_WORKER_CONCURRENCY=5
EMAIL_MAX_RETRIES=3
```

Three retries means a maximum of four delivery attempts, including the initial attempt, unless expiration or permanent failure prevents further attempts.

Implement three priority levels:

- Critical
- High
- Normal

Reserve processing capacity for critical OTP and authentication emails.

Implement:

- Immediate email processing.
- Scheduled email processing.
- Concurrent email delivery.
- Retry with exponential backoff and jitter.
- Configurable retry intervals.
- Email expiration.
- Cancellation of eligible queued emails.
- Worker heartbeat.
- Worker health monitoring.
- Worker crash recovery.
- Processing leases.
- Graceful shutdown.
- Dead-letter handling.
- Duplicate request prevention.
- Idempotency keys.
- Safe delivery reconciliation.

Do not hold database transactions open during external provider requests.

Do not intentionally send expired OTPs or expired authentication emails.

Do not rely exclusively on PostgreSQL notifications. The durable queue must recover missed notifications and worker restarts.

## 13. Email lifecycle

Implement typed email statuses using enums.

Include appropriate statuses such as:

- `queued`
- `scheduled`
- `processing`
- `retrying`
- `accepted`
- `delivered`
- `failed`
- `bounced`
- `cancelled`
- `expired`
- `delivery_unknown`

Validate allowed status transitions.

Distinguish between provider acceptance and confirmed delivery.

SMTP acceptance must not automatically be marked as confirmed inbox delivery.

Track provider delivery attempts separately.

Permanently failed emails must not be retried automatically.

## 14. Email templates

Use repository-based HTML templates with Jinja2.

Use English initially, but structure templates so additional languages can be supported later.

Support product-specific branding.

Implement shared components for:

- Headers
- Footers
- Logos
- Buttons
- Colors
- Typography
- Common layouts

Use responsive email-compatible HTML and plain-text alternatives.

Validate required template variables and escape untrusted content.

### LogsBee templates

- Registration OTP
- Login OTP
- Two-factor authentication OTP
- Password reset OTP
- User invitation
- Welcome email
- Password changed notification
- Suspicious login notification
- Security alert
- Account deletion notification
- Organization-related notification

### DocsBee templates

- Document sharing
- Document edit request
- Edit request approved
- Edit request rejected
- Payment reminder
- Payment confirmation
- Document retention warning
- Document expiration notification
- Case hearing reminder
- Google Drive backup failure
- Client communication

Implement template versioning and template previews.

Use configurable branding assets. Do not invent official company logos or contact information.

Do not implement database-managed template editing initially.

Do not implement email attachments initially.

## 15. API endpoints

Use `/api/v1` as the base API path.

Implement:

```text
POST   /api/v1/emails/send
POST   /api/v1/emails/bulk
GET    /api/v1/emails
GET    /api/v1/emails/{email_id}
POST   /api/v1/emails/{email_id}/retry
POST   /api/v1/emails/{email_id}/cancel

GET    /api/v1/templates
POST   /api/v1/templates/preview

GET    /api/v1/providers/status
GET    /api/v1/providers/usage

POST   /api/v1/webhooks/{provider}

GET    /health
GET    /ready
GET    /metrics
```

Add other endpoints only when necessary.

Apply appropriate authentication, permissions and product isolation.

Email submission endpoints must return HTTP 202 after durable queue insertion.

Manual retry must not restore deleted sensitive payloads. If the payload is no longer available, require a new authorized email request.

## 16. Typed API responses and Swagger documentation

This is a mandatory requirement.

Every API endpoint must use proper Pydantic request and response models.

Do not use generic strings, untyped dictionaries or `Any` everywhere.

Use relevant data types:

- UUID
- Boolean
- Integer
- Float
- Datetime
- EmailStr
- Enum
- Optional
- Typed lists
- Typed nested models
- Appropriate constrained fields

Use consistent response structures with meaningful response messages, machine-readable response codes and correct HTTP status codes.

Example HTTP 202 response:

```json
{
  "success": true,
  "code": "EMAIL_QUEUED",
  "message": "Email queued successfully.",
  "data": {
    "email_id": "550e8400-e29b-41d4-a716-446655440000",
    "status": "queued",
    "priority": "critical",
    "attempt_count": 0,
    "created_at": "2026-12-12T15:00:00Z",
    "scheduled_at": null
  }
}
```

Example HTTP 401 response:

```json
{
  "success": false,
  "code": "TOKEN_EXPIRED",
  "message": "Service authentication token has expired.",
  "data": null
}
```

Use enums or other appropriate typed definitions for machine-readable response codes.

Implement consistent exception handlers, including request validation errors.

Use appropriate HTTP status codes:

- 200 — Success
- 201 — Resource created
- 202 — Request accepted
- 400 — Invalid request
- 401 — Authentication failed
- 403 — Permission denied
- 404 — Resource not found
- 409 — Conflict
- 422 — Validation error
- 429 — Rate limit exceeded
- 500 — Internal server error
- 503 — Service unavailable

Do not return HTTP 200 for failed requests.

Document every applicable response in Swagger.

The `/docs` and `/openapi.json` documentation must include:

- Endpoint descriptions.
- Request schemas.
- Response schemas.
- Relevant field types.
- Enum values.
- Success response examples.
- Error response examples.
- HTTP status codes.
- JWT Bearer authentication.
- Pagination parameters.
- Field descriptions.
- Required and optional fields.

Add automated tests to verify OpenAPI response schemas and actual API responses.

Use native response formats where required, such as Prometheus metrics.

## 17. Security and encryption

Implement AES-256-GCM encryption for sensitive queued email payloads.

Protect:

- OTP values.
- Password reset tokens.
- Invitation tokens.
- Sensitive template variables.
- Sensitive email content.

Implement:

- Unique cryptographically secure encryption nonces.
- Authenticated encryption.
- Encryption key versioning.
- Encryption key rotation.
- Environment-based encryption key configuration.
- Secure payload deletion after processing or expiration.

Retain non-sensitive delivery metadata for 90 days.

Do not store sensitive content in:

- Application logs.
- Audit logs.
- Error messages.
- Provider attempt logs.
- Performance logs.
- Monitoring metrics.

Never expose provider credentials, JWT private keys or encryption keys through APIs.

Implement:

- Email header injection prevention.
- HTML injection prevention.
- Request size limits.
- Bulk request limits.
- Rate limiting.
- Recipient suppression.
- Product isolation.
- Provider-specific webhook authentication.
- Webhook replay and duplicate event protection.
- Secure SMTP TLS configuration.
- Restricted development recipient allowlists.
- Dependency vulnerability scanning.

Disable email open and click tracking by default where provider configuration permits.

Document SPF, DKIM and DMARC configuration requirements.

## 18. CRON and maintenance jobs

Do not use CRON for regular email delivery.

The separate worker handles:

- Sending emails.
- Scheduled delivery.
- Retries.
- Expiration checks.
- Queue recovery.

Use CRON or independently executable scheduled jobs for:

- Deleting email logs older than 90 days.
- Cleaning expired sensitive payloads.
- Cleaning expired audit records according to the retention policy.
- Cleaning old provider usage records.

Implement:

- Environment-based activation.
- Configurable schedules.
- Dry-run support where applicable.
- PostgreSQL advisory locking to prevent overlapping jobs.
- Execution logging.
- Safe batch deletion.
- Appropriate error handling.

Do not delete active queued emails or records still required for delivery reconciliation.

Do not configure production CRON infrastructure yet.

## 19. Environment files — mandatory

Create and maintain:

```text
.env
.env.example
env/.env.development
env/.env.development.example
env/.env.production
env/.env.production.example
```

Implement a clear environment selection mechanism with documented precedence.

All API processes, worker processes, Alembic migrations and maintenance jobs must use consistent environment configuration.

Every environment variable must have a descriptive comment explaining:

- What it controls.
- Its purpose.
- Its default value where applicable.
- Allowed values where applicable.
- Units where applicable.
- Security considerations where applicable.

Organize environment files into clearly labeled sections.

Example:

```dotenv
# ==================================================
# EMAIL WORKER CONFIGURATION
# ==================================================

# Maximum number of emails processed concurrently by
# a single email worker process.
# Default: 5
EMAIL_WORKER_CONCURRENCY=5

# Maximum number of retries after the initial delivery
# attempt. A value of 3 permits up to 4 total attempts.
EMAIL_MAX_RETRIES=3

# Number of days to retain non-sensitive email logs
# before the maintenance job removes them.
EMAIL_LOG_RETENTION_DAYS=90

# Enables detailed performance timing logs without
# recording sensitive email content.
PERFORMANCE_TIMING_ENABLED=true
```

Include configuration for:

- Application
- Environment selection
- Database
- Database connection pooling
- JWT authentication
- Encryption
- Email providers
- SMTP
- Provider failover
- Queue
- Worker
- Retry policies
- Rate limiting
- Email expiration
- Log retention
- CRON jobs
- Monitoring
- Performance
- Local testing
- Product branding

Maintain synchronization between actual environment files and example files whenever new variables are added.

Real environment files must be excluded from Git.

Example environment files must be committed without actual credentials.

Use safe development defaults and validate required production settings.

Do not enable insecure production defaults.

## 20. Performance requirements

Prioritize API response time and email delivery latency.

Development performance targets:

| Operation              | Target                                    |
| ---------------------- | ----------------------------------------- |
| Email submission API   | p95 under 100 ms                          |
| Email status API       | p95 under 100 ms                          |
| Queue insertion        | Under 50 ms                               |
| Idle worker activation | Under 100 ms                              |
| Provider acceptance    | Typically 1–3 seconds, provider-dependent |

Implement:

- Asynchronous HTTP requests.
- Non-blocking SMTP delivery.
- Database connection pooling.
- Persistent HTTP connections.
- SMTP connection reuse where safe.
- Efficient database indexes.
- Optimized queue queries.
- JWT public-key caching.
- Compiled template caching.
- Configurable worker concurrency.
- Reserved OTP processing capacity.
- Efficient pagination.
- Minimal unnecessary database queries.
- Configurable connection and response timeouts.

Measure separately:

- API response time.
- Database query time.
- Queue insertion time.
- Queue waiting time.
- Template rendering time.
- Worker processing time.
- Provider response time.
- Total email processing time.

Use structured performance logs controlled through:

```dotenv
PERFORMANCE_TIMING_ENABLED=true
```

Run automated load tests with 10, 50 and 100 concurrent requests.

Test critical OTP processing during normal email queue congestion.

Document the test environment, workload, measured results and identified bottlenecks.

Do not claim that performance targets have been achieved unless verified through testing.

## 21. Monitoring and reliability

Implement structured logging and Prometheus-compatible metrics.

Track:

- API request count.
- API response time.
- Queue size.
- Oldest queued email age.
- Email processing count.
- Email delivery attempts.
- Provider acceptance count.
- Confirmed delivery count.
- Failure count.
- Retry count.
- Provider response time.
- Provider availability.
- Worker heartbeat.
- Worker concurrency.
- Database connection health.

Include request tracking IDs for troubleshooting.

Do not include recipient addresses, OTPs, tokens or other sensitive values as metric labels.

Implement health and readiness checks.

Protect operational endpoints appropriately.

Do not build a monitoring frontend.

## 22. Automated testing

Create comprehensive automated tests covering:

### Unit tests

- Email services.
- Provider adapters.
- Template rendering.
- Template variable validation.
- Encryption and decryption.
- JWT authentication.
- Response schemas.
- Retry calculations.
- Status transitions.

### API tests

- All implemented endpoints.
- Authentication.
- Authorization.
- Product isolation.
- Pagination.
- Idempotency.
- Input validation.
- HTTP status codes.
- Response messages.
- OpenAPI schemas.

### PostgreSQL integration tests

- Alembic migrations.
- Queue insertion.
- Concurrent queue claiming.
- Database constraints.
- Duplicate prevention.
- Transaction handling.
- Worker recovery.
- PostgreSQL notifications.
- Fallback polling.
- Maintenance job locking.

### Worker and reliability tests

- Priority processing.
- OTP processing.
- Concurrent delivery.
- Scheduled delivery.
- Retry behavior.
- Provider failover.
- Circuit breaker.
- Provider timeouts.
- Worker crashes.
- Worker restarts.
- Expired emails.
- Graceful shutdown.
- Dead-letter handling.
- Ambiguous provider acceptance.

### Security tests

- Invalid JWT signatures.
- Expired JWTs.
- Unauthorized services.
- Unauthorized products.
- Revoked credentials.
- Key rotation.
- Email injection.
- HTML injection.
- Rate limiting.
- Encryption key rotation.
- Sensitive data leakage.
- Webhook authentication.
- Webhook replay protection.

### Retention tests

- Sensitive payload deletion.
- Expired payload cleanup.
- 90-day log retention.
- Dry-run behavior.
- Protection of active email records.

### Performance tests

- Concurrent API requests.
- Bulk email submission.
- Queue processing latency.
- Database query performance.
- OTP processing under load.

Use a separate test database.

Never run destructive tests against development or production databases.

Use mock providers for automated tests.

Run the complete regression suite before completing development.

## 23. Code quality and CI/CD

Configure:

- Ruff linting.
- Ruff formatting.
- mypy type checking.
- Pytest.
- Test coverage reporting.
- Dependency vulnerability scanning.
- Alembic migration verification.

Create GitHub Actions workflows for:

- Automated tests.
- PostgreSQL integration tests.
- Linting.
- Type checking.
- Migration verification.
- Dependency security checks.

Do not configure automatic production deployment.

Use meaningful Git commit messages.

Do not commit secrets, generated private keys, virtual environments, local database dumps or unnecessary generated files.

## 24. README.md — mandatory

Create a comprehensive and understandable `README.md`.

Include:

1. Project overview.
2. Purpose of the email service.
3. Features.
4. Architecture.
5. Technology stack.
6. Project structure.
7. Prerequisites.
8. Windows installation instructions.
9. Linux installation instructions.
10. Virtual environment creation and activation.
11. Dependency installation.
12. PostgreSQL database creation.
13. Environment file configuration.
14. Development and production environment selection.
15. Alembic migration commands.
16. JWT key generation.
17. Test service registration.
18. Test JWT generation.
19. Starting the FastAPI server.
20. Starting the separate email worker.
21. SMTP configuration.
22. Gmail SMTP configuration.
23. Optional Mailpit configuration.
24. Email provider switching.
25. Automatic provider failover.
26. Swagger documentation.
27. Example API requests and responses.
28. Email templates and branding.
29. Queue processing and retries.
30. CRON and maintenance jobs.
31. Monitoring and health checks.
32. Security configuration.
33. Automated testing.
34. Performance testing.
35. Troubleshooting.
36. Future integration guidance for LogsBee products.

Verify that the documented installation and startup commands actually work.

## 25. Implementation phases

Complete development incrementally.

### Phase 1 — Project initialization

- Create feature branch.
- Create and activate virtual environment.
- Initialize project structure.
- Configure dependencies.
- Configure environment files.
- Configure PostgreSQL.
- Configure Alembic.
- Implement application startup.
- Implement health endpoints.
- Run initial tests.

### Phase 2 — Database and authentication

- Implement database models.
- Create migrations.
- Implement service clients and public keys.
- Implement RS256 JWT authentication.
- Implement product-level permissions.
- Implement typed API response foundation.
- Run tests.

### Phase 3 — Email providers

- Implement provider interface.
- Implement Mailjet.
- Implement Brevo.
- Implement Resend.
- Implement SMTP.
- Implement mock provider.
- Implement provider error classification.
- Run provider tests.

### Phase 4 — Email queue and worker

- Implement PostgreSQL queue.
- Implement LISTEN/NOTIFY.
- Implement fallback polling.
- Implement separate worker.
- Implement concurrency.
- Implement priority processing.
- Implement scheduling.
- Implement retries.
- Implement worker recovery.
- Run concurrency and integration tests.

### Phase 5 — Templates and branding

- Implement template rendering.
- Implement shared email components.
- Implement LogsBee templates.
- Implement DocsBee templates.
- Implement template versioning.
- Implement template preview.
- Run template tests.

### Phase 6 — Email APIs and delivery management

- Implement email submission APIs.
- Implement bulk email submission.
- Implement status APIs.
- Implement cancellation and retry APIs.
- Implement provider failover.
- Implement circuit breaker.
- Implement provider webhooks.
- Implement suppression and usage tracking.
- Complete typed Swagger documentation.
- Run API and reliability tests.

### Phase 7 — Security and maintenance

- Implement AES-256-GCM encryption.
- Implement encryption key rotation.
- Implement sensitive payload deletion.
- Implement 90-day log retention.
- Implement maintenance jobs.
- Implement rate limiting.
- Implement security protections.
- Run security and retention tests.

### Phase 8 — Monitoring and performance

- Implement structured logs.
- Implement performance timing.
- Implement Prometheus metrics.
- Implement worker heartbeat.
- Optimize database queries.
- Run automated load tests.
- Fix identified performance issues.

### Phase 9 — Final verification and documentation

- Complete README.md.
- Verify all environment files.
- Verify environment variable comments.
- Verify naming conventions throughout the repository.
- Verify Swagger request and response schemas.
- Verify Alembic migrations.
- Configure GitHub Actions.
- Run Ruff.
- Run mypy.
- Run security checks.
- Run the complete regression suite.
- Verify local SMTP testing.
- Verify installation and startup instructions.
- Prepare the final implementation report.

## 26. Final acceptance criteria

Development is complete only when:

- The standalone email API runs successfully.
- The separate worker runs successfully.
- PostgreSQL queue processing works reliably.
- All four real email provider adapters are implemented.
- SMTP is configurable for local testing.
- Provider switching works through environment variables.
- Automatic failover is configurable and safe.
- JWT service authentication works.
- Email templates render correctly.
- Product isolation works.
- Sensitive payload encryption and deletion work.
- Email retry and recovery work.
- Email expiration works.
- Maintenance jobs work.
- API response models are properly typed.
- Swagger documents relevant success and error responses.
- Environment files contain descriptive comments.
- Naming conventions are consistently followed.
- README installation instructions are complete and verified.
- Automated tests pass.
- Performance testing results are documented.
- Existing LogsBee repositories remain unchanged.
- No production deployment has occurred.
- The feature branch has not been merged into main.

If live provider credentials are unavailable, test provider adapters using mocked responses and clearly document which live delivery tests remain pending. Do not invent successful test results.

## 27. Final implementation report

After completing development, provide:

- Implementation summary.
- Completed features.
- Repository structure.
- Git branch name.
- Git commits.
- Database tables.
- Alembic migration status.
- API endpoints.
- Environment variables added.
- Security measures.
- Automated test results.
- Lint and type-check results.
- Performance test results.
- Known limitations.
- Pending manual tests.
- Exact commands to start the API.
- Exact commands to start the worker.
- Exact instructions to test SMTP delivery.
- Recommended next steps.

Do not merge into main.

Follow Section 28 for continuous implementation, checkpoints and context handoffs.

## 28. Context window management and development handoff — mandatory

Use the Codex VS Code extension for continuous, phase-wise development. Do not require Codex CLI, automated session orchestration or separate development tracking files.

### 28.1 Single persistent handoff file

Create `DEVELOPMENT_HANDOFF.md` in the repository root at the beginning of Phase 1, after verifying the repository and feature branch, before substantial implementation work.

Store the complete approved requirements from Sections 1–28 in a clearly separated requirements section of this file. Preserve all requirements, examples, acceptance criteria and restrictions, including those not yet implemented. Keep a separate, concise progress section in the same file. Do not replace the requirements with a lossy summary when updating progress.

Update the same file after every completed phase, at meaningful subtask checkpoints during large phases, before context compaction or exhaustion when foreseeable, and before stopping for any blocker. Keep it synchronized with the actual repository. Commit the handoff file with verified phase checkpoints on the feature branch; do not commit secrets or unverified application changes merely to create a checkpoint.

Do not create AGENTS.md, separate implementation-plan or progress documents, JSON state files or development orchestration scripts solely for context management. This restriction does not prohibit the README, application scripts, tests or other files required by the approved implementation plan.

### 28.2 Required handoff contents

Maintain the following information in DEVELOPMENT_HANDOFF.md:

1. Project objective and complete approved implementation requirements.
2. Mandatory restrictions, naming conventions and acceptance criteria.
3. Approved architectural, technical and security decisions.
4. Current Git branch, recent relevant commit IDs and working-tree status.
5. Current phase and exact current subtask.
6. Completed, partially implemented and pending phases and features.
7. Relevant repository structure and important file paths.
8. Database models and Alembic migration status.
9. Implemented API endpoints and pending API work.
10. Environment variables added or changed, without secret values.
11. Virtual environment and local development setup.
12. Actual test commands, results, failures and tests not yet run.
13. Security protections implemented and remaining security work.
14. Known issues, blockers, assumptions and deviations.
15. Uncommitted changes and how to safely resume them.
16. Exact next implementation task, relevant files and verification commands.
17. Remaining acceptance criteria and manual tests.
18. Instructions for resuming in a new Codex conversation.

Never include passwords, private keys, OTPs, tokens, provider credentials, sensitive email content or other secrets. Record configuration names and safe placeholders only. Never invent test results or mark incomplete work as complete.

### 28.3 Context management and safe stopping

Continue through the approved implementation phases automatically without waiting for approval after each phase. Use context efficiently and avoid repeated analysis, unnecessary file reads and excessive terminal output.

When context usage reaches approximately 75–80% of the available window, if that information is accessible, or when you anticipate insufficient context for the next task:

- Do not begin another major task.
- Finish the current subtask only if safe and feasible.
- Run relevant automated tests and record actual results.
- Preserve incomplete work without destructive Git operations.
- Commit completed, verified changes to feature/email-service.
- Update DEVELOPMENT_HANDOFF.md and verify its progress against Git and the actual implementation.
- Stop safely and explicitly ask me to open a new Codex chat in the same repository.
- Provide the exact continuation prompt below.

Do not depend on access to an exact context percentage. If it is unavailable, use phase and subtask checkpoints proactively. Automatic context compaction may occur without advance notice; the persistent checkpoint must allow recovery even if that happens. Do not claim that you can automatically open a new VS Code chat or reset account usage limits.

### 28.4 Continuation prompt for a new Codex chat

Provide the following text whenever a new conversation is required:

> Continue development of logsbee-email-service on the existing feature/email-service branch. Read DEVELOPMENT_HANDOFF.md completely, including all approved requirements, before making changes. Verify the current Git branch, Git status, recent commits, relevant code, migration state and recorded test results. Resume from the exact next incomplete task. Preserve existing and uncommitted work; do not repeat completed work unnecessarily. Activate the existing Python 3.12 virtual environment before installing dependencies or running Python commands, or use its interpreter explicitly. Follow all documented requirements, naming conventions, security protections and restrictions. Run relevant automated tests after each phase and fix failures before proceeding. Continue automatically through the remaining phases. Update the same DEVELOPMENT_HANDOFF.md at every phase and meaningful subtask checkpoint and before another context handoff. Stop safely on a context handoff, genuine blocker, required approval, usage limit or project completion. Do not modify other LogsBee repositories, deploy to production or merge into main. Resume implementation now.

### 28.5 Final execution instructions

Begin with Phase 1 and continue through all nine implementation phases. Do not stop after merely preparing another implementation plan or creating the handoff file. Ask questions only when a genuinely blocking decision, missing credential or required approval prevents safe progress. Respect sandbox and approval restrictions.

Stop only for a necessary context handoff, genuine blocker, required approval, usage limit or project completion. If interrupted unexpectedly, the latest saved checkpoint and actual repository state must be sufficient to resume safely.

At project completion, update DEVELOPMENT_HANDOFF.md with the final verified status and provide the implementation report required by Section 27. Do not merge into main or deploy to production.

Begin development now.

---

# Progress checkpoint

## Current state

- Branch `feature/email-service`. Prior checkpoints `c233839` (email APIs), `ef3f472` (templates), and `b769d2b` (queue and worker). Phase 6 provider and authentication checkpoint `5046085`. Phase 7 checkpoint `f302d63`. Phase 8 monitoring checkpoint `6b77fa1`. The latest checkpoint records Phase 9 local verification.
- Existing .venv uses Python 3.12.10. Use its explicit interpreter and executable tools.
- The implementation and local verification for Phases 1 through 9 are recorded here. Live provider verification and the latency targets remain open.
- The complete approved requirements above were restored from the original paste and saved as UTF-8.

## Local databases and actual verification

- The local existing server authenticated both databases. Runtime and development migrations use `DATABASE_URL` from the configured shell or root/development environment file. Test commands use `TEST_DATABASE_URL` from the shell, `env/.env.test`, or the existing ignored `env/.env` fallback. The two URLs are guarded for localhost and the required database names before changes.
- Both named databases were initially empty and migrated through `0004_provider_events` using `python -m scripts.local_database development upgrade` and `python -m scripts.local_database test upgrade`. No temporary PostgreSQL instance was created and no unrelated database was changed.
- `python -m pytest -q --require-postgres` passed **40 tests** on the existing server, exclusively using isolated schemas in `logsbee_email_test`. Ruff and mypy passed (47 source files). The only test warning was the existing Starlette/httpx TestClient deprecation.

## Implementation

- Phases 1 through 5 delivered the API, authentication foundation, async SQLAlchemy and Alembic, providers, encrypted PostgreSQL queue with independent worker, and 22 versioned email templates. Queue delivery and template tests passed on the existing test database.
- Phase 6 has submission, bulk, status, cancellation and retry APIs, provider status and product/client scoped usage APIs, and typed error responses with Swagger examples. Provider callbacks require configured credentials. Mailjet uses Basic authentication, Brevo uses Bearer authentication, and Resend uses a timestamped signature. Replayed callbacks do not change state twice. Confirmed bounces and complaints can suppress delivery within one product. Raw callback content is discarded.
- Separate attempt IDs and a PostgreSQL circuit breaker allow failover only after a known transient rejection. Unknown results stop automatic sending. Authenticated callbacks reconcile unknown delivery where the external provider reports a correlatable event. SMTP lacks this callback.
- Public RSA keys are cached by PEM. The service and key status still come from PostgreSQL on each request. The local credential command adds a rotation key, revokes a key, and activates or deactivates a service. Signed request tests cover overlapping keys, revocation and deactivation.
- Added migrations `0003_provider_circuits` and `0004_provider_events`, including a backward-compatible lease ID backfill and tables `provider_circuits`, `provider_events`, and `suppressed_recipients`. Earlier migrations are `0001_service_credentials` and `0002_email_queue`.
- Key files: `app/workers/email_worker.py`, `app/services/provider_health.py`, `app/services/provider_events.py`, `app/api/providers.py`, `app/api/provider_webhooks.py`, and `scripts/manage_service_credentials.py`. Provider callback and circuit settings are documented in `.env.example` and README. Real provider deliveries and callbacks still need manual verification with credentials.

## Resume

1. Use the latest Performance Optimization V1 entries at the end of this file for the exact next task. The earlier entries retain the implementation history and measured baselines.
2. Start provider verification with the loopback SMTP smoke only after the performance disposition is approved. Live tests additionally require provider configuration and an explicitly authorized recipient.
3. Verify remaining acceptance criteria on the existing approved databases. Update this file at each meaningful checkpoint and use Section 28.4 if a context handoff is required.

## Phase 7 security and retention checkpoint

- Added AES envelope key IDs and a rotation key ring. Existing version 1 ciphertext and keyed suppression/idempotency hashes remain compatible. The stable index key can be configured separately when retiring the original encryption key.
- Added a shared PostgreSQL rate limit per service and per UTC minute, with Retry-After on HTTP 429, and a byte limit applied before request JSON is parsed. Local registration uses exclusive private-key file creation and the Windows-compatible event loop.
- The `app.jobs.email_maintenance` command supports dry runs, bounded batches, and advisory locking. It expires pending payloads, retires completed metadata after 90 days by default, cleans old provider/counter/heartbeat data, and re-encrypts pending payloads on demand. Active and unresolved delivery records are preserved. Environment comments and README document key rotation and maintenance.
- Applied `0005_service_request_limits` to both approved databases. The revision creates `service_request_limits` and the email history cleanup index. A guarded dry run on development completed with no records selected and no cleanup applied.
- `python -m pytest -q --require-postgres` passed **43 tests** against the existing `logsbee_email_test`. New tests cover rate-limit concurrency, body limits, cleanup dry run, retention, advisory locking, and encryption rotation. Ruff and mypy passed for 50 source files.

## Phase 8 monitoring and benchmark checkpoint

- Added database readiness, validated request IDs, structured operation timings, and authenticated Prometheus API/queue/attempt/circuit/worker metrics. Metric labels use bounded route/status/provider values and omit recipients and credentials.
- Normal queue submission now inserts and notifies in a single SQL statement and queries the prior record only for a replay or invalid schedule. Notifications still take effect only after commit.
- Required PostgreSQL regression passed **48 tests**. Ruff and mypy passed (52 source files). The performance tests used actual RSA credentials, in-process FastAPI HTTP transport, and the existing PostgreSQL server. No provider network was used.
- Latest submission/status p95 milliseconds: 10 concurrent 1374.47/639.35; 50 concurrent 3341.56/3578.65; 100 concurrent 7147.51/4932.64. The baseline before combining insertion and notification was 779.98/365.15, 2103.85/1996.25, and 12415.38/3628.00, respectively. The local p95 target of 100 ms was not met. Both runs include the local database pool and rate-limit contention; the one-sample differences do not establish consistent improvement. The critical delivery test started the mock provider in 77.15 ms with normal work blocked.
- The first local dependency audit found vulnerable cryptography, pip and pytest versions. Phase 9 changes to requirements, CI, async test configuration and environment examples are in the working tree, and installation of patched versions has started. Do not claim a clean security scan until the follow-up audit passes.

## Phase 9 release verification

- Final regression: 49 passed with PostgreSQL required and 81% application coverage. Ruff formatting/lint and mypy passed. One upstream Starlette TestClient deprecation warning remains.

- Final schema head is `0005_service_request_limits` on `logsbee_email` and `logsbee_email_test`. Both guarded checks authenticated, and `alembic check` on development found no model drift. The test suite and live startup smoke used guarded, isolated schemas in the existing test database. No second PostgreSQL instance was created.
- API and worker ran as separate processes. The API returned HTTP 200 from `/ready` and the worker wrote its heartbeat. The loopback SMTP test accepted two synthetic messages on a single reused connection. Mailjet, Brevo, Resend, and external SMTP delivery remain to be verified with live credentials. The SMTP adapter does not replay a message after an ambiguous transmission failure.
- The local scan initially identified advisories in installed pip, cryptography, and pytest. They were upgraded to pip 26.3.1, cryptography 50.0.2, and pytest 9.2.0. The follow-up `pip-audit --local` reported no known vulnerabilities and `pip check` reported no broken requirements.
- Added a GitHub Actions workflow for Ruff, mypy, guarded migration, required PostgreSQL regression with coverage, and dependency auditing. Workflow and Compose YAML parsed locally. Hosted execution requires a pull request or manual dispatch.
- The README documents PowerShell and Linux setup, selected environment files, service credentials, all feature groups, local SMTP testing and provider callback setup. Checked-in environment examples contain placeholders and local defaults. Real environment files remain ignored. The full requirements and checkpoint are saved in UTF-8.

### Implementation summary and operational inventory

- Queue and credentials tables: `service_clients`, `service_public_keys`, `queued_emails`, `email_attempts`, `worker_heartbeats`, `provider_circuits`, `provider_events`, `suppressed_recipients`, and `service_request_limits`.
- Routes: `/api/v1/emails/send`, `/api/v1/emails/bulk`, `/api/v1/emails`, `/api/v1/emails/{email_id}`, `/api/v1/emails/{email_id}/cancel`, `/api/v1/emails/{email_id}/retry`, `/api/v1/templates`, `/api/v1/templates/preview`, `/api/v1/providers/status`, `/api/v1/providers/usage`, `/api/v1/webhooks/{provider}`, `/health`, `/ready`, and `/metrics`.
- Important configuration groups: database URLs, provider credentials and callback authentication, failover order and circuit tuning, worker concurrency and leases, retry and retention windows, JWT limits, encryption and index keys, sender and product branding, request limits, and performance logging. See `.env.example`, `env/` examples, and README for exact values and units.
- Start API: `.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8090 --loop app.core.event_loop:create_event_loop`.
- Start worker: `.\.venv\Scripts\python.exe -m app.workers.email_worker`.
- Local SMTP setup, key registration and the test request are in the README under Local SMTP smoke test. Use the loopback sink before switching on a live provider.
- The Phase 8 measurements did not satisfy the 100 ms API p95 targets. The successful critical-lane test measured 77.15 ms to mock-provider start with normal delivery blocked. Hosted CI and live delivery measurements remain external verification steps.
- No deployment, merge, or change to another LogsBee database or repository occurred.

## Performance Optimization V1 — audit checkpoint (2026-12-13)

### Scope and safety

- Completed the requested audit only. No application code, schema, dependency, environment file, or other repository was changed. Temporary measurement plugins were written under the system temp directory and removed after each run. The database inspection was read-only; PostgreSQL load tests used the existing `logsbee_email_test` database, generated isolated schemas, and dropped those schemas through the existing fixture.
- Branch `feature/email-service`, HEAD `63bd0c0` (`Verify release locally and add PostgreSQL continuous integration`). The worktree was clean before the handoff update. No merge or deployment occurred.
- Used the existing Python 3.12 virtual environment. No live provider or SMTP network calls were made.

### Baseline measurements

Command: `\.venv\Scripts\python.exe -m pytest -q --require-postgres -m performance -s`. Three independent runs of the existing authenticated in-process ASGI benchmark produced these p95 response times (milliseconds):

| Concurrent requests | Submission p95, runs 1 / 2 / 3 | Status p95, runs 1 / 2 / 3 | 100 ms target |
| ---: | ---: | ---: | --- |
| 10 | 558.92 / 308.13 / 653.61 | 520.23 / 185.03 / 413.69 | Missed in all runs |
| 50 | 1,638.94 / 947.24 / 1,582.43 | 1,193.07 / 1,005.66 / 1,198.48 | Missed in all runs |
| 100 | 2,487.20 / 2,642.28 / 3,333.32 | 2,113.58 / 2,176.69 / 1,952.37 | Missed in all runs |

- All three performance runs passed: **4 passed, 45 deselected** each; the one existing Starlette/httpx TestClient deprecation warning remained. Critical delivery started the mock provider in **58.74 ms** and **67.47 ms** in the two instrumented runs while normal work was blocked. This meets the 100 ms critical-start target in those local test runs.
- The benchmark is in-process (`httpx` ASGI transport), exercises real RS256 authentication and the local PostgreSQL test database, and does not include network/TLS/load-balancer latency or provider calls. It times a burst of N submissions followed by N status reads. It is a development baseline, not a production capacity result.
- Pool configuration distinction: production application engine in `app/database/session.py` is configured for `pool_size=10` and `max_overflow=20`; the benchmark's `tests/test_postgres_queue.py` fixture creates a separate engine without those parameters, so SQLAlchemy defaults apply (5 pooled connections plus 10 overflow). The instrumented pool numbers below describe this test fixture, not the runtime pool configuration.

### Profile and bottleneck evidence

- Temporary SQLAlchemy event instrumentation across the three concurrent API benchmark cases measured async pool checkout waits: **p50 547.726 ms, p95 2,024.679 ms, p99 2,787.455 ms, maximum 3,112.085 ms** over 689 checkouts. The sample includes fixture setup and teardown as well as request traffic, so it is a strong saturation signal but not a production pool-wait distribution. The benchmark's 5+10 pool is smaller than the configured runtime pool.
- Instrumented statement execution totals across the same benchmark process: rate-limit counter upsert 338 statements, **88.642 ms average**; service/public-key lookup 351 statements, **54.582 ms average**; queued-email statements 394, **32.876 ms average**. These are aggregate client-side statement durations and include database lock/network wait, not pure PostgreSQL CPU time.
- Existing application stage histograms over the three loads recorded 326 service lookups totaling 342.902 seconds (**1,052 ms mean**), 163 queue insertion stages totaling 122.641 seconds (**752 ms mean**), 160 email lookups totaling 42.362 seconds (**265 ms mean**), and 163 template render stages totaling 0.093 seconds (**0.57 ms mean**). Service lookup stage currently wraps `AsyncSession.execute`, so it includes connection checkout and query execution. Queue insertion stage includes ORM/cryptographic preparation, SQL, and commit. These values identify database wait and persistence as the cost center; template rendering is negligible.
- Warm-token authentication CPU check: 3,000 synthetic cached-key RS256 verifications, **0.291 ms mean, 0.232 ms p50, 0.518 ms p95, 0.826 ms p99**. This isolates signature/claims verification and excludes DB lookup and the shared rate limit. RSA verification is not the high-latency cause in this profile.
- The authenticated service lookup retrieves the service and public-key rows for every API call. The parsed RSA key is cached by PEM, while active/revoked status stays database-backed. Authentication then upserts and commits the same `service_request_limits` row for a given service and UTC minute. That row lock serializes requests from that service. Queue submission performs its own durable insert/notification and commit. Status reads still pay the shared limiter path before their email lookup.
- The counter upsert's average observed execution time (88.6 ms) and the pool's long checkout tail under load make the shared counter and pool saturation the leading bottlenecks. Exact PostgreSQL row-lock wait was not separated from statement/network time in this audit; confirm it with wait-event/lock sampling in the next controlled profile before selecting a limiter design. Raising the pool alone could move contention to PostgreSQL and should not be treated as a fix without measurement.

### Database analysis

- Guarded, read-only inspection of local `logsbee_email`: PostgreSQL reported `max_connections=100`, `shared_buffers=128 MiB`, `work_mem=4 MiB`, `effective_cache_size=4 GiB`; at inspection time there was 1 active and 4 idle session(s). These are local machine settings and are not representative of production hardware.
- `pg_stat_statements` is not installed, so persistent query aggregates were unavailable. Query plans were examined with `EXPLAIN` (not `EXPLAIN ANALYZE`) against the migrated local development schema. Service-key lookup uses the unique `service_public_keys.key_id` index then the `service_clients` primary key; rate counter uses its composite primary key; queue claim uses `ix_queued_emails_claim`. No missing index was evident for these representative query shapes. The queue plan used an index scan with the expected pending-state and availability filters. Row counts are local and do not establish plan quality at production volume.
- Findings do not support template compilation, provider calls, queue-claim indexing, or RS256 CPU as causes of these API p95s. Main contributors are checkout contention in the benchmark pool, serialized per-service rate-limit updates, and multiple sequential database round trips on authenticated submission/status paths. The relative contribution of pool wait vs. limiter row lock remains to be measured on the configured runtime engine.

### Prioritized next implementation tasks (do not change security requirements)

1. **P0 — complete.** Bounded operation histograms, database statement categories, local pool occupancy/peak/timeout counters, stage timings and fixed-label metric tests are implemented. SQL statement timings exclude checkout, while authenticated operation timings include checkout and query. No sensitive values or IDs enter metric labels.
2. **P0 — complete.** The repeatable benchmark runs local Uvicorn against an isolated `logsbee_email_test` schema with the configured 10+20 pool and samples `pg_stat_activity` lock events. Nine before cases are recorded above. No production or other database was touched.
3. **P1 — complete.** PostgreSQL-backed adaptive per-process leases reduce shared-counter locking while maintaining a hard global per-service/minute maximum. Reservations are committed before local permits; one-permit fallback preserves the final remainder. Immediate credential checks and 429 semantics remain.
4. **P1 — complete.** Authentication now projects only fields required for credential verification, but still reads service/key activation and revocation state from PostgreSQL on every request. Parsed public-key caching and all RS256/issuer/audience/subject/time/key-id/product/scope checks remain.
5. **P2 — reduce submission/status round trips only where transaction semantics permit.** Profile current commits and inspect whether limiter consumption and queue persistence can share a transaction while preserving `429` enforcement, idempotency, durable insert-before-202, post-commit notification semantics, and rollback correctness. Avoid holding transactions over provider I/O. Add/adjust targeted PostgreSQL tests before any such change.
6. Re-run regression, security, limiter concurrency, OpenAPI, and performance verification after each accepted implementation. Compare against the table above and the 100 ms p95 targets; do not claim target achievement until repeated results pass on a representative runtime setup.

### Exact current state and resume

- Performance audit is complete and implementation is active with user approval. P0 telemetry changed `app/core/observability.py`, `app/database/instrumentation.py`, `app/database/session.py`, `app/api/metrics.py`, `app/api/authentication.py`, `app/api/emails.py`, `app/services/email_queue.py`, and `app/core/errors.py`; classifier coverage is in `tests/test_database_instrumentation.py`. README telemetry behavior is documented.
- P0 telemetry checks: `python -m pytest -q --require-postgres tests/test_database_instrumentation.py tests/test_health.py tests/test_service_authentication.py tests/test_postgres_queue.py::test_service_rate_limit_is_shared_across_database_sessions` passed **13 tests**. Ruff passed. mypy passed for 53 source files. The existing Starlette/httpx deprecation warning remains.
- No database schema, environment variable or pool size was changed. Local `logsbee_email_test` is guarded and remains at revision `0005_service_request_limits`.
- Added `scripts/performance_benchmark.py` for repeated authenticated HTTP tests through real Uvicorn. It creates/migrates a uniquely generated schema in guarded local `logsbee_email_test`, starts loopback-only Uvicorn with the app's 10+20 pool, uses generated synthetic credentials, samples aggregate `pg_stat_activity` lock events without retaining query text, and drops only the generated schema on completion. README documents exact invocation and data safety.
- Runtime baseline command: `python -m scripts.performance_benchmark --repeat 3 --concurrency 10,50,100`. All nine cases completed with 202 for every submit and 200 for every status read; 0 pool timeouts; wait sampler succeeded. The output was captured for each repeat. Pool peak was 9/10 with no overflow at concurrency 10, and 30/30 with 20 overflow connections at concurrency 50 and 100.
- Runtime p95 milliseconds, repeats 1 / 2 / 3: concurrency 10 submission **365.34 / 738.65 / 685.31**, status **186.54 / 321.24 / 366.10**; concurrency 50 submission **2,933.92 / 2,575.14 / 1,843.75**, status **2,073.66 / 1,291.99 / 1,226.22**; concurrency 100 submission **8,257.18 / 7,354.37 / 4,303.42**, status **5,571.80 / 4,419.16 / 3,904.40**. All exceed their 100 ms targets.
- PostgreSQL wait samples with 20 ms polling found `service_request_limits` lock waits in 0/13, 4/27 and 2/35 samples at concurrency 10; 78/167, 42/124 and 24/94 at concurrency 50; and 165/460, 171/389 and 94/271 at concurrency 100. Sampling can miss shorter waits, but repeated samples directly confirm that the shared per-service counter row is a contention hotspot.
- At concurrency 100, rate-limit statement totals were **81.10 s, 78.09 s and 37.87 s** across 202 statements in each process. Token verification totals were **0.356 s, 0.324 s and 0.211 s** across 202 calls; RSA verification remains a small share. Queue insertion statement totals were 48.69 s, 51.08 s and 25.50 s across 101 submissions. Pool saturation is also present at 50/100: runtime uses all 10 base plus 20 overflow connections, without timing out. Do not increase pool limits absent new evidence.
- These runtime results supersede the earlier smaller-pool-only diagnosis: the actual configured runtime pool saturates at 50+ concurrent requests, while lock sampling and statement timing separately implicate serialized rate-limit updates. Use the same benchmark command and schema-isolation guarantees for post-change comparisons.
- P0 stage checks: Ruff passed, mypy passed for 54 source files, and the full nine-case runtime benchmark completed successfully. A separate 10-request smoke also verified all 202/200 outcomes and emitted pool/stage/query metrics. The benchmark harness cleanup removed its generated schema; migration head is unchanged.
- P1 rate-limit implementation: `app/services/service_rate_limiter.py` now uses per-process, per-service UTC-minute leases, adaptively reserved up to 8 permits based on local in-flight demand. PostgreSQL atomically updates the existing shared service/minute counter; leases are committed before local use, with a single-permit fallback when a full lease will not fit. The shared sum therefore cannot exceed the configured maximum. A restarted process may conservatively strand unused reserved permits until the minute changes; there is no over-admission. The API still queries service and key activation/revocation from PostgreSQL on every request. No schema, environment variable, pool size or security policy changed.
- Rate limiter verification: tests simulate two and four independent limiter instances sharing PostgreSQL. They pass the exact global cap under concurrency, preserve `429`/`Retry-After`, and prove a 40-request concurrent burst acquires at most 10 leases. `python -m pytest -q --require-postgres tests/test_postgres_queue.py tests/test_service_authentication.py` passed **28 tests** (including worker, in-process performance and critical delivery tests). Ruff and mypy passed (55 files).
- Identical runtime benchmark after the rate-limit change: `python -m scripts.performance_benchmark --repeat 3 --concurrency 10,50,100`. All 9 cases returned 202/200 with no 429 or pool timeout; all three lock samplers saw zero rate-limit lock-wait samples. Counter updates at concurrency 100 fell from **202 per process before** to **112 / 121 / 117** after; their total statement time fell from **37.87–81.10 s** to **1.12–1.41 s** (about 96–99% less). At concurrency 50 updates fell from 102 to 65–68, with zero sampled limiter-lock waits after.
- Runtime p95 after rate limiting, repeats 1 / 2 / 3 (milliseconds): concurrency 10 submission **494.48 / 1,199.54 / 650.90**, status **166.28 / 371.57 / 270.74**; concurrency 50 submission **2,834.93 / 1,792.36 / 3,696.60**, status **1,637.38 / 1,379.46 / 1,776.54**; concurrency 100 submission **3,911.28 / 3,665.13 / 3,699.41**, status **6,121.44 / 4,231.39 / 3,578.53**. Comparing medians: concurrency-100 submission p95 improved about 50%, status about 4%; concurrency 50 regressed about 10% and 27%, and concurrency 10 improved about 5% and 16%. These results are variable and all miss the 100 ms target. The rate counter itself is materially faster, while service lookup/queue work and full 30-connection pool usage remain.
- P1 authentication projection completed; its before/after measurements and revocation/rotation verification are recorded below. The next task is the P2 transaction/queue round-trip review.
- P1 authentication projection completed in `app/api/authentication.py`: the join selects only client ID/name, issuer/audience, product/permission arrays, active flags, key ID, PEM and revocation timestamp. It does not cache status or credential rows. Existing signed-request tests verified overlapping-key rotation, revocation of the old key, and immediate service deactivation. Targeted verification passed **11 tests**, Ruff passed, and mypy passed (55 files).
- Identical runtime benchmark after authentication projection: `python -m scripts.performance_benchmark --repeat 3 --concurrency 10,50,100`. All 9 cases returned 202/200 with no 429, pool timeout, or sampled lock wait. At concurrency 100, authentication statement totals fell from **10.64–11.57 s** to **7.87–8.82 s** over 202 calls (roughly 24–31%); service lookup stage sums fell from 82.67–90.60 s to 62.26–66.52 s (roughly 20–31%). At 50, auth statement sums were 7.57–11.92 s over 102 requests, reflecting substantial run variation. Pool peak remained 30/30 at 50/100.
- Runtime p95 after authentication projection, repeats 1 / 2 / 3 (milliseconds): concurrency 10 submission **752.92 / 453.96 / 2,424.16**, status **375.51 / 238.56 / 1,422.13**; concurrency 50 submission **3,084.60 / 4,188.74 / 2,956.01**, status **1,477.36 / 2,363.44 / 1,569.85**; concurrency 100 submission **2,817.16 / 2,873.79 / 2,618.47**, status **3,446.23 / 3,869.77 / 4,063.20**. Compared with the post-limiter/pre-projection medians, concurrency-100 submission improved about 24% and status about 9%; concurrency 50 was mixed (submission about 9% slower, status about 4% faster). All remain above target and run variability is material.
- Current exact next task: inspect transaction boundaries and queue statement timings to determine which additional database round trips can be removed safely. The queue already inserts and notifies in one CTE; preserve durable HTTP 202, idempotency conflict handling, transaction rollback, post-commit notification behavior, and never hold transactions across provider I/O. Make one measured change at a time and rerun the same runtime benchmark.
- Verification command for existing baseline: `\.venv\Scripts\python.exe -m pytest -q --require-postgres -m performance -s`. This command was run three times for this audit; every run passed all 4 selected performance tests.
- The complete Sections 1–28 requirements above remain unchanged. Preserve every listed security, privacy, reliability, architecture, branch, deployment, and repository restriction during optimization.

## Performance Optimization V1 - implementation progress (2026-12-13)

### P2 queue persistence batch

- Implemented `EmailQueue.submit_many` in `app/services/email_queue.py` and routed both `/send` and `/bulk` through it. Valid new messages are inserted in one PostgreSQL multi-row `INSERT ... ON CONFLICT DO NOTHING ... RETURNING` statement with `pg_notify` in the same statement. Conflicting idempotency keys are resolved with one batched identity lookup. Invalid delivery windows are checked before insertion. Exact duplicate keys in one request return the same queued row in original response order; changed request content still returns 409.
- The API still commits once before returning HTTP 202. PostgreSQL notifications remain transaction-bound and visible only after commit. Payload encryption, digest comparison, service/product/idempotency uniqueness, rollback behavior, and separation from provider requests are preserved. No schema, environment variable, pool size, or infrastructure changed.
- Added PostgreSQL tests for order-preserving duplicates, idempotent replay, conflicting payloads, invalid-window behavior, rollback safety, and post-commit notification behavior.

### Repeatable bulk benchmark and measurements

- Extended `scripts/performance_benchmark.py` with an authenticated real-Uvicorn `/bulk` workload (`--bulk-size 10`). It uses the same isolated generated schema and runtime pool as the single request workload. The before and after commands were identical: `\.venv\Scripts\python.exe -m scripts.performance_benchmark --repeat 3 --concurrency 10,50,100 --bulk-size 10`.
- Bulk request p95 latency in milliseconds, repeats 1 / 2 / 3:

  | Concurrency | Before batching | After batching | Response outcomes |
  | ---: | --- | --- | --- |
  | 10 | 519.12 / 436.39 / 531.89 | 400.57 / 689.05 / 497.15 | 202 for all before and after |
  | 50 | 2,850.47 / 2,379.26 / 2,524.59 | 2,188.03 / 2,025.60 / 4,133.21 | Before all 202; after repeats 1-2 all 202, repeat 3 had one client `ReadError` |
  | 100 | 4,511.25 / 4,271.92 / 7,280.89 | 5,206.17 / 4,952.99 / 4,251.43 | The configured per-service request cap returned 429 in some repeats; one before run also had a client `ReadError` |

- Latency remains variable and exceeds the 100 ms p95 target. At concurrency 50 the first two after runs improved p95, but the third regressed alongside a client read error; this is not a consistent end-to-end latency win. The optimization is supported by SQL round-trip counts: at concurrency 50, queue-insert statement events fell from **551 to 101** in repeat 1, while all classified `email_queue` statements fell from **604 to 154**. At concurrency 10, these counts fell from **111 to 21** and **124 to 34**, respectively. At concurrency 100, the corresponding repeat-1 counts fell from **1,101 to 201** and **1,204 to 304**. This is an approximately 82% reduction in queue insert statements and a 73-75% reduction in all queue category statements for this new-message workload. Each result still requires a durable commit.
- At concurrency 100, total calls in a case can exceed the configured per-minute service limit, and `ReadError`/429 repeats are not valid latency samples. Do not use those cases to claim target compliance. The harness reports these outcomes explicitly. The runtime pool still reaches 30/30 at concurrency 50 and 100, and the pool size remains unchanged.

### Verification and next tasks

- Verification complete: `.venv` `pytest -q --require-postgres` passed **56 tests**; `pytest -q --require-postgres -m performance -s` passed **4 tests** (52 deselected). OpenAPI assertions are part of the full suite. Ruff passed for the repository and mypy passed for all **55 source files**. The only test warning is the existing Starlette/httpx TestClient deprecation.
- The latest dedicated performance run recorded submission/status p95 **319.73/189.03 ms** at concurrency 10, **1,051.37/589.50 ms** at 50, and **1,900.19/1,554.59 ms** at 100; all miss the 100 ms API targets. Critical mock-provider start measured **111.94 ms**, also missing the 100 ms target in this run. This reflects local run variability and supersedes no earlier passing observation; the targets remain unachieved consistently.
- P2 implementation is committed as `49dde43` (`Batch durable email queue submissions`) on `feature/email-service`; no schema or dependency changes were included. The worktree was clean immediately after that commit.
- Continue measured optimization toward the existing targets. Next, isolate pool checkout delay and remaining authentication/queue database time under repeated representative loads that stay below the per-service request cap. Do not raise pool sizes or change shared rate-limit caps without a controlled comparison that demonstrates a gain and preserves the global cap.

## Performance Optimization V1 — benchmark and worker verification (2026-12-13)

- Started from clean `feature/email-service` at `026ac63` with P2 implementation `49dde43`. The existing `.venv` runs Python 3.12.10. Both guarded localhost databases authenticated at Alembic head `0005_service_request_limits`, and `alembic check` detected no model drift. The starting regression reproduced **56 passed** with PostgreSQL required. Ruff lint and application mypy passed (55 files). Ruff 0.17.7 found four pre-existing formatting differences. `pip check` found no broken requirements. Hosted Actions lookup for `026ac63` returned HTTP 404 through the GitHub connector.
- Reworked the isolated Uvicorn benchmark in `c0436aa` to run send, status, and bulk independently with a unique synthetic service identity for each case. Expected HTTP success alone feeds latency and throughput. Unexpected responses, including 429s, and transport failures invalidate a case. The harness records the last HTTPX transport event and whether a new TCP connection started. It budgets every measured request and warmup against the configured minute cap, leaving rate enforcement in the application and exercising correctness in separate PostgreSQL tests. The previous PostgreSQL sampler had no actual sleep and never recorded its active-session counter. It now samples only labeled benchmark backends with a 20 ms interval. Initial benchmark outcome tests passed (two cases, including a sample with no successes).
- Benchmark-only probes separate queue-slot waiting, total acquisition, new connection setup, checkout holding time, transaction lifetime, driver commit, and event-loop lag. Status data is pre-seeded as synthetic terminal rows so the first authenticated call can be measured. This underrepresents status reads of larger queued payloads. A case is cold after readiness and warm after one successful untimed request. Environment output includes interpreter and package versions, OS, logical CPUs and safe PostgreSQL settings. No application rate limit, pool setting, migration or environment variable was added.
- The first instrumented warm burst sweep completed 11 valid cases before a concurrent harness edit interrupted the sweep. At 50 concurrent submissions the 10+20 pool peaked at 30, queue-slot wait p95 was 1,071 ms, and connection hold p95 was 1,372 ms. At 10, the first three cases had no slot waits but HTTP p95 was 761–767 ms. These are preliminary observations; a clean repeated baseline was started with `--workloads single,burst --temperatures warm,cold --concurrency 10,50,100 --repeat 3`.
- Reproduced a missed PostgreSQL notification between an empty worker claim and the subsequent wait. With a deterministic 3-second fallback and the real LISTEN connection synchronized, the baseline test measured **3,102.97 ms** from commit to mock-provider start. The worker now captures a wake event before each claim and atomically rotates and signals it on notification. Three matched retests measured **72.87 / 64.05 / 72.88 ms** post-commit. The existing normal-congestion test measured **202.24 / 59.03 / 97.61 ms** from submission start to mock-provider start, so the congestion target is still variable. Reserved critical capacity, fallback polls, queue durability, and provider transaction boundaries are preserved.
- Evaluated a one-statement queue claim using an UPDATE and a locking CTE. It reduced the claim SQL count from two to one, but measured **78.54 / 78.18 / 87.76 ms** in the forced idle-wakeup test and **88.33 / 73.48 / 52.06 ms** under congestion. The idle result regressed in each matched run. The candidate was discarded. Existing claim SQL and indexes are retained.
- Next: complete the clean repeated benchmark, then compare paced sustained workloads, smaller pool configurations, and client keepalive sensitivity. Profile checked-out but idle-in-transaction connections and measure one targeted authentication or transaction-lifetime candidate against the unchanged baseline. Live verification remains gated on the user's acceptance of performance limitations and separate authorization of a test recipient.

### Repeated local Uvicorn baseline

- Benchmark commit `c0436aa` and worker notification fix `c5210bf` were in place. The full baseline used `--workloads single,burst --temperatures warm,cold --concurrency 10,50,100 --repeat 3`. All **72 cases and 2,898 measured requests** succeeded with the expected 202 or 200. No 429 or transport error occurred. No other load benchmark ran concurrently. The local machine reported Windows 11, an Intel i5-12450H with 12 logical CPUs, Python 3.12.10, Uvicorn 0.56.0, SQLAlchemy 2.1.10, Psycopg 3.3.10, HTTPX 0.29.0, and PostgreSQL 17.12 with 100 maximum connections, fsync and synchronous commit enabled. The service cap was 300 requests per minute. Each bulk request held ten emails.
- Each latency cell below shows median p50 / p95 / p99 in milliseconds across the three repeats. Throughput is the median count of successful requests per second, including burst drain time. Single-request percentiles are the same within a case because each contains one measured request.

  | Workload | Temperature | Concurrency | Send p50 / p95 / p99 | Status p50 / p95 / p99 | Bulk p50 / p95 / p99 | Send / status / bulk req/s |
  | --- | --- | ---: | --- | --- | --- | --- |
  | Single | Warm | 1 | 69.9 / 69.9 / 69.9 | 62.2 / 62.2 / 62.2 | 99.4 / 99.4 / 99.4 | 14.3 / 16.0 / 10.0 |
  | Single | Cold | 1 | 207.7 / 207.7 / 207.7 | 166.7 / 166.7 / 166.7 | 197.1 / 197.1 / 197.1 | 4.8 / 6.0 / 5.1 |
  | Burst | Warm | 10 | 499.2 / 564.7 / 564.7 | 520.5 / 596.3 / 596.3 | 651.8 / 776.7 / 776.7 | 17.7 / 16.8 / 12.9 |
  | Burst | Warm | 50 | 2,107.6 / 2,529.9 / 2,540.5 | 1,843.2 / 2,063.7 / 2,074.5 | 2,625.2 / 3,193.1 / 3,209.7 | 19.7 / 24.1 / 15.6 |
  | Burst | Warm | 100 | 3,298.9 / 4,149.6 / 4,204.4 | 2,881.1 / 4,041.2 / 4,131.8 | 4,098.8 / 5,580.3 / 5,665.6 | 23.7 / 24.1 / 17.6 |
  | Burst | Cold | 10 | 915.7 / 958.1 / 958.1 | 582.8 / 609.0 / 609.0 | 917.1 / 940.2 / 940.2 | 10.4 / 16.4 / 10.6 |
  | Burst | Cold | 50 | 2,451.1 / 2,840.2 / 2,852.8 | 1,934.3 / 2,149.5 / 2,158.6 | 3,409.7 / 4,042.1 / 4,092.3 | 17.5 / 23.2 / 12.2 |
  | Burst | Cold | 100 | 4,715.8 / 5,790.8 / 5,883.9 | 3,090.9 / 3,722.5 / 3,770.0 | 4,449.8 / 6,281.6 / 6,329.4 | 17.0 / 26.4 / 15.8 |

- The durable queue insertion stage includes preparation, database work and commit. All six single-send cases were at or below 50 ms. Warm burst results at or below 50 ms were **16/30, 16/150, 27/300** for individual sends at 10/50/100, and **2/30, 3/150, 5/300** for bulk. The queue insertion target is not consistently met.
- The nine warm cases at concurrency 10 peaked at 8–9 connections without queue-slot waits. The nine cases at each of 50 and 100 all hit 30 connections and opened 29 physical connections while measured. At 50, queue-slot wait p95 across the nine cases was **508–1,434 ms**, transaction lifetime p95 **622–1,267 ms**, connect p95 **594–962 ms**, and commit p95 **80–130 ms**. At 100, the corresponding ranges were **981–2,864 ms**, **824–1,829 ms**, **732–1,194 ms**, and **90–223 ms**. Checkout holding time tracked transaction lifetime closely. Pool acquisition additionally includes creation or pre-ping. The commit numbers include network and client scheduling, and do not isolate disk fsync.
- PostgreSQL saw up to 30 idle-in-transaction benchmark backends at 100, with only five concurrently active in any warm sample at that concurrency. `ClientRead` dominated the sampled waits, with occasional WAL, object-lock and data-file events. No shared limiter-row lock wait was sampled in the warm matrix. At concurrency 100 warm send, the authentication lookup stage accumulated 117.1 seconds across 100 requests in repeat 1, including acquisition. Limit admission accumulated 54.3 seconds, including local coordination, 0.94 seconds of reservation SQL, and 1.43 seconds in the reservation commit stages. Token verification accumulated 0.128 seconds. Event-loop lag p95 across the warm 100-request cases ranged from 43 to 120 ms. These observations support testing shorter transaction holding and lower connect churn.
- One API process can open 30 connections. A separate worker has its own SQLAlchemy pool and an additional dedicated LISTEN connection. Worker claim, recovery, heartbeat, attempt and lease renewal may overlap. A standalone maintenance job also creates an engine and can retain an advisory-lock connection while processing work. Count all processes and reserved PostgreSQL slots against the server's 100-connection setting before making deployment sizing decisions. No runtime pool or PostgreSQL settings were modified.

### Paced traffic and pool sizing

- Warm paced cases used `--workloads sustained --temperatures warm --concurrency 50 --arrival-rate 25 --sustained-requests 120 --repeat 2`. The arrival window was 4.76 seconds plus drain, and each case fit the service cap. All 720 requests succeeded. The result format is p50 / p95 / p99 in milliseconds, followed by successful requests per second, repeats 1 and 2:

  | Operation | Repeat 1 | Repeat 2 |
  | --- | --- | --- |
  | Send | 1,135.2 / 1,949.2 / 2,067.7; 23.9 | 62.4 / 139.0 / 262.5; 24.9 |
  | Status | 46.0 / 69.2 / 137.9; 25.0 | 38.2 / 63.8 / 73.9; 25.0 |
  | Bulk | 2,018.8 / 2,951.8 / 3,636.7; 16.9 | 2,543.5 / 3,241.6 / 3,708.0; 16.6 |

- The alternative driver configuration used `--workloads burst --temperatures warm --concurrency 100 --pool-size 10 --max-overflow 0 --repeat 2`, with the same HTTP case parameters as the warm 100-request baseline. All 600 requests succeeded. Each case opened nine new physical connections compared with 29 on the 10+20 pool.

  | Operation | 10+20 p95 across three repeats (ms) | 10+0 p50 / p95 / p99 (ms), repeat 1 / 2 | 10+0 req/s, repeat 1 / 2 |
  | --- | --- | --- | --- |
  | Send | 4,035–5,458 | 3,369 / 4,445 / 4,474; 2,599 / 3,526 / 3,588 | 22.3 / 27.8 |
  | Status | 3,212–4,266 | 1,871 / 3,326 / 3,426; 1,847 / 3,121 / 3,226 | 29.1 / 30.9 |
  | Bulk | 5,540–6,698 | 3,720 / 5,277 / 5,322; 3,672 / 5,448 / 5,489 | 18.8 / 18.2 |

- The 10+0 pool improved status throughput and slightly improved bulk p95 in both runs, but bulk queue-slot wait p95 remained about 2.83 seconds, and the send p95 ranges overlapped. A narrower pool was not carried into runtime configuration on this local, single-process evidence.
- Repeated the six paced cases with `--no-keepalive`. All 720 requests succeeded. With reuse disabled, send p95 was **1,732.5 / 584.1 ms**, status **249.0 / 104.2 ms**, and bulk **3,921.7 / 2,367.9 ms**. Comparison to the matching keepalive cases did not reproduce the historical `ReadError` with either connection policy. The historical run did not capture transport phases or keepalive state, so the cause remains unconfirmed. The revised harness records that context and treats transport failures separately from HTTP 429.

### Authentication transaction experiment

- Tested releasing the already-read credential transaction before waiting for a process-local limiter lease. The candidate still queried PostgreSQL for every credential and used the same durable shared counter. The eight selected JWT rotation/revocation, rate limit, idempotency, bulk, and notification tests passed. The candidate ran with `--workloads burst --temperatures warm --concurrency 10,100 --repeat 3`, using the same case parameters as the corresponding baseline cases. All 18 cases and 990 requests succeeded.

  | Concurrency | Operation | Before median p95 (ms) | Candidate median p95 (ms) | Candidate median p50 / p99 (ms) | Candidate median req/s |
  | ---: | --- | ---: | ---: | ---: | ---: |
  | 10 | Send | 564.7 | 644.1 | 557.8 / 644.1 | 15.5 |
  | 10 | Status | 596.3 | 518.8 | 429.8 / 518.8 | 19.3 |
  | 10 | Bulk | 776.7 | 930.6 | 822.3 / 930.6 | 10.7 |
  | 100 | Send | 4,149.6 | 4,547.8 | 3,746.2 / 4,602.6 | 21.7 |
  | 100 | Status | 4,041.2 | 3,496.3 | 2,978.9 / 3,527.6 | 28.3 |
  | 100 | Bulk | 5,580.3 | 5,699.9 | 4,174.0 / 5,752.9 | 17.3 |

- At concurrency 100, the candidate lowered median case queue-slot wait p95 from 1,808 to 915 ms for send and from 2,847 to 1,090 ms for bulk. Extra rollbacks and reacquisitions offset that gain, and both submission routes regressed at both tested concurrency levels. The candidate was reverted. The existing immediate revocation and service activation checks, strict distributed cap, product checks, and JWT validation remain in the application.

### Remaining acceptance and provider tests

- The V1 changes improve measurement accuracy and correct a missed worker wake-up. The local burst and bulk API targets and the queue insertion target remain unmet under load. A matching 25 requests/second paced status workload met its p95 target in both keepalive repeats. Worker start met 100 ms after commit in the repeated forced notification test, with variation still present in the broader congestion test. Provider acceptance and confirmed delivery were outside the benchmark.
- The evidence does not establish that the API targets are impossible on other hardware. No pool or architecture change is proposed as an established fix. Obtain approval before broadening the target environment or changing the architecture. Use the same rate-safe benchmark on an agreed representative runtime to distinguish local Windows scheduling and client connection costs from architecture limits.
- The pre-existing loopback SMTP test is recorded under Phase 9. A fresh smoke follows approval to proceed on the documented performance baseline. The local development provider currently points to a loopback SMTP host. No external SMTP login, Mailjet pair, Brevo key, Resend key, or associated webhook credentials are configured in the selected local settings.
- For the authorized loopback smoke, use the README Local SMTP smoke test with the loopback sink, restricted recipient allowlist, and synthetic content. Verify transport acceptance and the stored `accepted` status. SMTP acceptance does not confirm inbox delivery.
- For live delivery after separate explicit recipient authorization, configure only the selected provider in the existing ignored environment or secret store. Gmail SMTP needs a permitted sender/account, the SMTP login and password or app password, and verified TLS. Mailjet uses `MAILJET_API_KEY`, `MAILJET_API_SECRET` and the webhook Basic authentication pair. Brevo uses `BREVO_API_KEY` and `BREVO_WEBHOOK_TOKEN`. Resend uses `RESEND_API_KEY` and `RESEND_WEBHOOK_SECRET`. The HTTPS provider tests still need verified sender configuration and an authorized callback endpoint.
- For each selected live provider, verify API or SMTP acceptance independently from actual delivery, authenticated webhook ingestion where supported, replay and delivery reconciliation, usage accounting, and scoped suppression. Verify failover only after a confirmed transient rejection and confirm there is no second delivery after an ambiguous result. These behaviors have automated coverage, but live evidence is pending. Never commit or paste real credentials.

### Verification of the committed implementation

- Feature branch `feature/email-service`. The implementation commits for this checkpoint are `c0436aa` (rate-safe HTTP benchmark and pool probes), `c5210bf` (worker notification race fix and regression test), and `4c94553` (rate-limit test stabilization, environment comments, and Ruff formatting). This checkpoint is the local record of the remaining approval and manual work. No changes were pushed, deployed, or merged.
- The first final regression run had one pre-existing rate-limit test fail after its counter lookup crossed a UTC minute boundary. Both direct limiter tests now give every request and the subsequent counter query a single shared timestamp. The production limiter is unchanged. Five targeted rate-limit and worker tests passed on retest.
- Final `python -m pytest -q --require-postgres --cov=app --cov-report=term` passed **59 tests** with **81%** application coverage. This includes security, OpenAPI, concurrent queue, worker, retention, authorization, and provider adapter tests. The separate `python -m pytest -q --require-postgres -m performance -s` passed **4 tests** with 55 deselected. The upstream Starlette/httpx TestClient deprecation warning remains.
- The dedicated in-process tests measured send/status p95 of **1,009.04/679.09 ms**, **2,479.67/1,653.55 ms**, and **4,897.49/2,435.95 ms** at 10, 50 and 100 concurrent requests. The critical mock-provider start with normal congestion was **131.35 ms** measured from submission start. The benchmark tables above contain the separate real-Uvicorn results.
- Ruff formatting and lint passed. Application and script mypy passed for **56 source files**. The Python 3.12 environment satisfied the documented development requirements in an offline pip dry run. `pip check` found no broken requirements. `pip_audit --local` completed against PyPI and found no known vulnerabilities.
- Both existing local databases authenticated at `0005_service_request_limits`. `alembic check` found no model drift in either. A current read-only `EXPLAIN` in the test database used the unique key ID and client primary key for auth, the product history index for the owned status lookup on this local dataset, and the priority claim index for queue claims. The local plans do not justify a new index. No generated benchmark schemas remained.
- The README API and worker entry points ran as separate processes with an isolated test schema and mock provider. The API returned HTTP 200 from `/ready`, and the worker recorded its heartbeat. The commands to start each process and the exact loopback SMTP instructions are in the README. Environment examples were checked for descriptive comments and consistent keys with the selected local profiles. Real environment files and the virtual environment remain ignored. No environment variables, tables, migrations or public endpoints were added.
- The existing hosted workflow could not be verified through the authorized GitHub connector, which returned HTTP 404. Hosted execution and the fresh loopback and live provider checks remain pending. This local verification did not send any external email.

### Resume from this checkpoint

1. Obtain the user's decision on proceeding with provider verification on the measured local baseline or running the same benchmark on an approved representative environment before evaluating architectural changes.
2. After approval of the performance disposition, run the README loopback SMTP smoke. Obtain private provider configuration and an explicitly authorized test recipient before any live delivery. Complete the per-provider acceptance, delivery, webhook, reconciliation, failover, metering, and suppression checks above.
3. Record live results and accessible hosted CI in this file. Use the Section 27 inventory under Phase 9 together with this checkpoint to finish the implementation report. Use the exact Section 28.4 prompt if a new development conversation is needed.

## Manual testing and final verification (2026-12-13)

The user approved manual delivery verification on the measured Performance Optimization V1 baseline. Further local performance optimization is paused. The original targets and documented limitations still apply. Representative runtime benchmarking remains a separate approval decision.

### Fresh loopback SMTP smoke

- Started on clean `feature/email-service` at `1f35438` with Python 3.12.10 from the existing `.venv`. Both approved local databases reported `0005_service_request_limits`. The recorded performance and regression results above describe that commit.
- **Pass.** A fresh loopback SMTP listener, real Uvicorn API and separate SMTP worker used an isolated migrated schema in `logsbee_email_test`. The real service-registration and RS256 token commands ran with a temporary synthetic private key. `/health`, `/ready`, `/docs` and `/openapi.json` responded. The email list rejected a request without a token and accepted the signed request.
- **Pass.** Before the worker started, the single submission returned HTTP 202, and an independent PostgreSQL connection saw the committed `queued` row with encrypted payload and zero attempts. The worker processed it and a second sequential submission. The SMTP listener accepted two synthetic multipart messages for a reserved example address over exactly one connection and observed a successful NOOP before reuse.
- **Pass.** Both API and PostgreSQL records ended in `accepted`. Each had one SMTP attempt with outcome `accepted` and a cleared payload. The SMTP sink supplied transport acceptance only. No inbox delivery was inferred. The generated schema, temporary credentials, listener, and child processes were cleaned up. No external SMTP connection was made.

### Gmail setup and first live test

1. Enable 2-Step Verification on the Gmail account being used for the test. Create an app password in the Google Account settings if the account permits it. If the option is unavailable, check the account policy with the administrator. The SMTP adapter uses SMTP password authentication. [Google app-password instructions](https://support.google.com/mail/answer/185833?hl=en)
2. Put the following values in the ignored `env/.env.development` file. Create it from `env/.env.development.example` only if it is missing. Leave any development worker stopped during the setup. Keep the account details and app password in the local file. [Google SMTP server settings](https://support.google.com/mail/answer/7104828)

   ```dotenv
   EMAIL_PROVIDER=smtp
   EMAIL_FAILOVER_ENABLED=false
   EMAIL_ALLOWED_RECIPIENT_DOMAINS=gmail.com
   SMTP_HOST=smtp.gmail.com
   SMTP_PORT=587
   SMTP_SECURITY=starttls
   SMTP_USERNAME=<full Gmail address>
   SMTP_PASSWORD=<16-character Google app password without display spaces>
   SMTP_FROM_EMAIL=<same Gmail address>
   SMTP_FROM_NAME=LogsBee
   ```

   | Variable | Purpose |
   | --- | --- |
   | `EMAIL_PROVIDER` | Selects the SMTP adapter. |
   | `EMAIL_FAILOVER_ENABLED` | Keeps the first live test on Gmail alone. |
   | `EMAIL_ALLOWED_RECIPIENT_DOMAINS` | Allows the authorized recipient's domain. Use `gmail.com` when testing to the configured Gmail mailbox. This is a domain-level restriction. |
   | `SMTP_HOST`, `SMTP_PORT`, `SMTP_SECURITY` | Select Google's SMTP server, port 587 and verified STARTTLS. |
   | `SMTP_USERNAME`, `SMTP_PASSWORD` | Authenticate the Gmail account with its full address and app password. |
   | `SMTP_FROM_EMAIL`, `SMTP_FROM_NAME` | Set the authorized sender address and visible display name. |

3. Verify queue encryption settings as described in the README's Start the worker section. The current local development configuration did not have a usable key. A fresh local queue needs `EMAIL_ENCRYPTION_KEY` containing a locally generated Base64-encoded 32-byte key. Keep existing keys wherever there is encrypted data. The API and worker must use the same key configuration. The isolated SMTP smoke used a temporary key.
4. Confirm when configuration is ready and expressly authorize one test message to the configured Gmail account, or identify a different authorized recipient. The test can use a fresh isolated queue with one synthetic message. Verify that the service records `accepted`, then check receipt separately in the authorized inbox. Live Gmail delivery stays **Pending** until configuration and recipient authorization are confirmed.

### Numbered local functional checklist

The **Pass** entries reflect observed results with a real API, worker, and local SMTP listener or the guarded maintenance CLI. The repeatable interactive commands below use the README's [Local SMTP smoke test](README.md#local-smtp-smoke-test) configuration and startup commands. While following this checklist, use loopback SMTP, disable failover, and use the reserved `example.com` domain. Start with the worker stopped to inspect the committed queue before SMTP processing. The isolated smoke used `logsbee_email_test` with a generated schema. The README's interactive workflow uses the existing development database.

#### Local PowerShell helpers

Run these from the repository root. Registration and token creation are Steps 2 and 3. Keep the terminal and disposable private key local.

```powershell
$manualPython = '.\.venv\Scripts\python.exe'
$manualBase = 'http://127.0.0.1:8090'
$manualName = 'manual-' + [guid]::NewGuid().ToString('N').Substring(0, 12)
$manualKey = Join-Path $env:LOCALAPPDATA "LogsBee\ManualKeys\$manualName.pem"
$manualPermissions = @('--permission','email:send','--permission','email:read',
    '--permission','email:manage','--permission','template:read','--permission','provider:read')

$registration = & $manualPython -m scripts.register_service_client --service-name $manualName --issuer $manualName --product logsbee --product docsbee --private-key-path $manualKey @manualPermissions
if ($LASTEXITCODE -ne 0) { throw 'Service registration failed' }
$manualKeyId = ($registration | Select-String '^Service registered\. Key ID: (.+)$').Matches[0].Groups[1].Value

function Get-ManualToken([string]$Product) {
    & $manualPython -m scripts.create_service_token --private-key-path $manualKey --key-id $manualKeyId --issuer $manualName --subject $manualName --product $Product @manualPermissions
    if ($LASTEXITCODE -ne 0) { throw 'Service token creation failed' }
}
$logsbeeToken = Get-ManualToken 'logsbee'
$logsbeeHeaders = @{ Authorization = "Bearer $logsbeeToken" }
$docsbeeHeaders = @{ Authorization = 'Bearer ' + (Get-ManualToken 'docsbee') }

function Invoke-ManualApi {
    param([string]$Path, [string]$Method = 'GET', [object]$Payload = $null,
          [hashtable]$Headers = $logsbeeHeaders)
    $request = @{ Uri = "$manualBase$Path"; Method = $Method; Headers = $Headers
                  UseBasicParsing = $true; ErrorAction = 'Stop' }
    if ($null -ne $Payload) {
        $request.ContentType = 'application/json'
        $request.Body = ConvertTo-Json -InputObject $Payload -Depth 8
    }
    try {
        $response = Invoke-WebRequest @request
        [pscustomobject]@{ Status = [int]$response.StatusCode
                          Json = ($response.Content | ConvertFrom-Json) }
    } catch {
        if ($null -eq $_.Exception.Response) { throw }
        [pscustomobject]@{ Status = [int]$_.Exception.Response.StatusCode
                          Json = $_.ErrorDetails.Message }
    }
}

function New-ManualEmail([string]$Template = 'welcome') {
    @{ recipient = 'mailbox@example.com'; template_name = $Template
       idempotency_key = [guid]::NewGuid().ToString('N') }
}

function Get-ManualStatus([string]$EmailId) {
    Invoke-ManualApi "/api/v1/emails/$EmailId"
}
```

Tokens expire after five minutes by default. Reassign `$logsbeeToken = Get-ManualToken 'logsbee'` and `$logsbeeHeaders = @{Authorization="Bearer $logsbeeToken"}` before repeating an authenticated request with an expired token. Refresh the DocsBee header in the same way with the DocsBee product.

1. **Pass — health and readiness.** Run `Invoke-ManualApi '/health' -Headers @{}` and `Invoke-ManualApi '/ready' -Headers @{}`. Both return 200 with `status=ok`.
2. **Pass — service registration.** Run the registration command in the helper block. It reports a key ID and private key path. The synthetic registration used each product under its own service identity. The interactive command uses one service authorized for both products.
3. **Pass — RS256 JWT.** Run the token commands in the same block. `Invoke-ManualApi '/api/v1/emails'` returns 200 with the LogsBee token. `Invoke-ManualApi '/api/v1/emails' -Headers @{}` returns 401.
4. **Pass — Swagger route and bearer contract. Pending — browser click-through.** Open `http://127.0.0.1:8090/docs`, choose **Authorize**, paste the token value, and execute `GET /api/v1/emails`. Expect 200. The local smoke verified the page, OpenAPI bearer scheme and authenticated route programmatically.
5. **Pass — single send and SMTP acceptance.** With the worker stopped, run `$singleBody = New-ManualEmail; $single = Invoke-ManualApi '/api/v1/emails/send' POST $singleBody; $singleId = $single.Json.data.email_id`. Expect 202 and `queued` from `Get-ManualStatus $singleId`. Verify the database row below, start the worker and repeat the status command until `accepted`. Repeat with a fresh body after the first acceptance to test connection reuse on a sink that exposes connection counts. The smoke observed one connection and a NOOP for two sequential sends.
6. **Pass — bulk.** Run `$bulk = Invoke-ManualApi '/api/v1/emails/bulk' POST @{emails=@((New-ManualEmail),(New-ManualEmail))}; $bulk.Json.data | ForEach-Object { Get-ManualStatus $_.email_id }`. Expect 202 with two distinct IDs and eventually `accepted` for both.
7. **Pass — registration OTP.** Run the OTP block below with `$otpTemplate = 'registration_otp'`. Expect 202, `critical` priority and eventually `accepted`. The sink shows the synthetic code and subject `Verify your email`.
8. **Pass — login OTP.** Run the same block with `$otpTemplate = 'login_otp'`. Expect the same status progression with subject `Your sign-in code`.
9. **Pass — password reset OTP.** Run the same block with `$otpTemplate = 'password_reset_otp'`. Expect the same progression with subject `Your password reset code`.
10. **Pass — template previews.** Run `Invoke-ManualApi '/api/v1/templates'` and `Invoke-ManualApi '/api/v1/templates/preview' POST @{name='welcome'; variables=@{}}`. Expect a 200 template list and a 200 preview with `subject`, `html_body` and `text_body`. Previews do not enqueue messages.
11. **Pass — product branding and isolation.** Run `Invoke-ManualApi '/api/v1/templates/preview' POST @{name='document_sharing';variables=@{action_url='https://example.com/doc'}} -Headers $docsbeeHeaders`. Expect 200 and DocsBee branding. The same preview with the LogsBee headers returns 404. `Invoke-ManualApi "/api/v1/emails/$singleId" -Headers $docsbeeHeaders` returns 404.
12. **Pass — status and delivery attempts.** Run `Get-ManualStatus $singleId` and the read-only SQL below. Expect `accepted`, one attempt with provider `smtp` and outcome `accepted`, and no inferred inbox delivery.
13. **Pass — scheduled delivery.** Run `$scheduledBody = New-ManualEmail; $scheduledBody.scheduled_at = [DateTimeOffset]::UtcNow.AddSeconds(30).ToString('o'); $scheduled = Invoke-ManualApi '/api/v1/emails/send' POST $scheduledBody`. Expect 202 and `scheduled`. Run `Get-ManualStatus $scheduled.Json.data.email_id` before the due time and again after it. Compare the attempt's `started_at` with `scheduled_at` using the SQL below. The attempt must start at or after the due time.
14. **Pass — cancellation.** Create a fresh scheduled email as in Step 13 with two minutes of lead time, then run `Invoke-ManualApi "/api/v1/emails/$($scheduled.Json.data.email_id)/cancel" POST`. Expect 200 and `cancelled`. After the original due time, still expect no SMTP attempt and a null payload.
15. **Pass — retry.** Use a loopback SMTP test fixture that responds with a confirmed one-time 451 to the next message's DATA. Submit `$retry = Invoke-ManualApi '/api/v1/emails/send' POST (New-ManualEmail)`. Wait for `retrying`, then run `Invoke-ManualApi "/api/v1/emails/$($retry.Json.data.email_id)/retry" POST`. Expect 200, then one `retryable` attempt followed by one `accepted` attempt in SQL. Repeating the retry call after acceptance returns 409.
16. **Pass — idempotency.** Run `$replay = Invoke-ManualApi '/api/v1/emails/send' POST $singleBody`. Expect 202 and the original ID. Set `$singleBody.recipient = 'different@example.com'` and submit it again. Expect 409 and only the original attempt in SQL.
17. **Pass — expired OTP.** Run the OTP block with `AddSeconds(-5)` instead of `AddMinutes(4)`. Expect 422. To test expiry after queueing, stop the worker, submit a fresh OTP with `AddSeconds(15)`, wait until expiry and restart the worker. Expect `expired`, a null payload and zero attempts.
18. **Pass — worker restart and recovery.** Stop the local worker with Ctrl+C while the API stays running. Submit `$recovery = Invoke-ManualApi '/api/v1/emails/send' POST (New-ManualEmail)`. Expect 202 and `queued`. Start the worker again with `& $manualPython -m app.workers.email_worker`. Expect the existing ID to reach `accepted` once with one attempt.
19. **Pass — sensitive payload deletion.** Before starting the worker in Step 5, run the SQL below and expect `payload_deleted=false`. After acceptance repeat it and expect `true`. Check cancellation and expiration similarly without selecting ciphertext or message contents.
20. **Pass — provider usage.** Run `Invoke-ManualApi '/api/v1/providers/usage?days=1'` and repeat with `-Headers $docsbeeHeaders`. Expect 200 with counts grouped by provider and outcome. Compare the SMTP acceptance and retryable counts with the attempts for the relevant synthetic product and service.
21. **Pass — local recipient suppression with a seeded fixture. Pending — live provider callback.** To recheck locally, run `& $manualPython -m pytest -q --require-postgres tests/test_postgres_queue.py::test_signed_webhook_reconciles_ambiguous_delivery_and_suppresses_recipient`. In the manual pass, the seeded LogsBee suppression made the same synthetic recipient fail before SMTP with no attempt and a deleted payload. DocsBee still delivered to that address. A matching permanent bounce or complaint callback is verified separately with each configured provider.
22. **Pass — cleanup and synthetic rotation dry runs. Pending — regular development rotation until a usable local key is configured.** Run `& $manualPython -m app.jobs.email_maintenance cleanup` and, after key setup, `& $manualPython -m app.jobs.email_maintenance rotate`. Expect `dry_run=True` and reported counts. The cleanup CLI acquired its lock on the approved development database. Rotation with a valid synthetic key is checked separately in the isolated schema. With no configured key, rotation should exit 1 with an actionable configuration error.

#### OTP and read-only database checks

```powershell
$otp = New-ManualEmail $otpTemplate
$otp.variables = @{ code = 'LOCAL123'; expires_in_minutes = 5 }
$otp.expires_at = [DateTimeOffset]::UtcNow.AddMinutes(4).ToString('o')
$otpResult = Invoke-ManualApi '/api/v1/emails/send' POST $otp
Get-ManualStatus $otpResult.Json.data.email_id
```

Connect with `psql -h 127.0.0.1 -d logsbee_email -U <configured-local-role>`. Use the authorized local database login and the UUID from the test response.

```sql
\set email_id '<UUID from the response>'
SELECT status, attempt_count, scheduled_at, payload IS NULL AS payload_deleted
FROM queued_emails WHERE id = :'email_id'::uuid;

SELECT attempt_number, provider, outcome, started_at, finished_at
FROM email_attempts WHERE email_id = :'email_id'::uuid
ORDER BY attempt_number;
```

### Historical live provider checklist

This checklist records how the earlier provider verification was planned. The final report below supersedes its original status. For any separately authorized future send, use an isolated queue, one provider, failover disabled, an authorized sender and the approved recipient's domain. The HTTP providers use `SMTP_FROM_EMAIL` and `SMTP_FROM_NAME` as message sender fields.

| Order | Provider and private settings | Callback and expected states | Manual status |
| ---: | --- | --- | --- |
| 1 | `EMAIL_PROVIDER=mailjet`, `MAILJET_API_KEY`, `MAILJET_API_SECRET`, `MAILJET_WEBHOOK_USERNAME`, `MAILJET_WEBHOOK_PASSWORD` | Configure HTTPS Basic authentication at `/api/v1/webhooks/mailjet`. Verify the Mailjet message ID, `accepted` on provider success and its authenticated `sent` event, and the recipient's mailbox independently. The adapter maps Mailjet's `sent` event to `accepted`. [Mailjet webhook setup](https://dev.mailjet.com/docs/email-api/webhooks/webhooks-overview) | **Acceptance and inbox receipt passed. Live webhook deferred.** |
| Deferred | `EMAIL_PROVIDER=brevo`, `BREVO_API_KEY`, `BREVO_WEBHOOK_TOKEN` | Configure the transactional webhook's matching Bearer token at `/api/v1/webhooks/brevo`. Verify `accepted` and a separate move to `delivered` on the correlated authenticated delivery event. [Brevo webhook setup](https://developers.brevo.com/docs/secured-webhooks) | **Deferred — API key unavailable** |
| Deferred | `EMAIL_PROVIDER=resend`, `RESEND_API_KEY`, `RESEND_WEBHOOK_SECRET` | Configure the HTTPS endpoint at `/api/v1/webhooks/resend`. Set its signing secret privately. Verify `accepted` and a separate move to `delivered` on the signed `email.delivered` event. [Resend signature verification](https://resend.com/docs/webhooks/verify-webhooks-requests) | **Deferred — API key unavailable** |

For a future live callback check, verify the original attempt and usage with Steps 12 and 20. The application verifies signed requests against the raw request bytes and discards the callback payload. An invalid credential must return 401. Replaying a valid in-window callback for the same event must leave status and attempt count stable and report `applied_events=0`. Verify reconciliation from `delivery_unknown` and suppression after a permanent bounce or complaint. Fixture coverage passed. Live callback access remains deferred until an approved public HTTPS endpoint is available.

### GitHub Actions investigation

- **Pass — local workflow review.** `.github/workflows/verify_email_service.yml` parses with `pull_request` and `workflow_dispatch` triggers, read-only repository contents permission, an isolated PostgreSQL 17 CI service, Python 3.12, lint, mypy, migrations, required PostgreSQL tests and a dependency audit.
- **Pending — hosted verification.** The GitHub connector returned 404 even for repository metadata. The separate read-only Git remote query succeeded and showed the default `main` ref at `8d484d0`, with no advertised `feature/email-service` ref. The local tree at that remote default revision contains no workflow file. The connector's exact access restriction remains unconfirmed. GitHub can return 404 for private resources unavailable to the requesting identity. [GitHub REST troubleshooting](https://docs.github.com/en/rest/using-the-rest-api/troubleshooting-the-rest-api#404-not-found-for-an-existing-resource)
- Once publication and a pull request are approved, the existing pull request trigger is the route to a hosted run. Open the authorized PR's **Checks** tab or the repository's **Actions** tab, select **Verify email service**, open the run for the feature commit, and inspect the `verify` job's migration, test and audit steps. GitHub's **Run workflow** button requires the workflow to exist on the default branch and the operator to have write access. [GitHub manual workflow instructions](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow)

### Section 27 implementation report and next checkpoint

- **Implemented and locally verified.** The separate FastAPI API and worker use PostgreSQL for the durable encrypted queue, service credentials, attempt history, provider health, callbacks, suppression and usage. RS256 authorization, product isolation, distributed rate limiting, versioned templates, scheduled delivery, cancellation, retries and retention passed local checks. The repository layout, existing environment settings, database table inventory, API routes and exact startup commands are recorded in the Phase 9 inventory and README.
- **Manual defect corrected.** Rotation without a usable development encryption key originally emitted a traceback. Commit `cd340a8` makes the maintenance command exit with an actionable error. A direct CLI retest confirmed exit 1 and the missing-key explanation. The real cleanup dry run acquired its lock and found no eligible data. An isolated rotation dry run with one stale-key candidate reported one row and left its ciphertext intact. A rotation of the regular development queue still requires the correct encryption configuration.
- **Automated verification after the manual tests.** `python -m pytest -q --require-postgres --cov=app --cov-report=term` passed **59 tests** with **81%** coverage. The upstream Starlette TestClient deprecation warning remains. Ruff formatting and lint passed, mypy passed for **56 source files**, and the installed dependency audit reported no known vulnerabilities. The earlier four dedicated performance tests and 72 Uvicorn baseline cases remain recorded above. The benchmarks were not repeated for this manual phase.
- **Verified scope and limitations.** Both approved local databases use migration `0005_service_request_limits`, and both `alembic check` runs found no model drift. The tracked environment examples have descriptive comments and recognized keys. Tracked Python module names follow snake_case. The PowerShell checklist blocks parsed, and no generated smoke-test schemas remained. No new settings, tables, migration, public endpoints or external infrastructure were introduced. No external message, remote workflow dispatch, push, merge or deployment occurred. The work is on `feature/email-service`.
- **Partially verified.** Local transport acceptance, reuse and delivery processing passed. The Swagger bearer contract passed programmatic verification, with the browser click-through pending. Safe failover, ambiguous-outcome handling, callback authentication, replay and reconciliation passed local automated coverage. Live inbox receipt and provider behavior require authorized accounts and recipients.
- **Pending next action.** Obtain confirmation of the Gmail SMTP and queue key configuration and explicit authorization for one test recipient. Then send the isolated one-message test and verify acceptance and mailbox receipt separately. Mailjet, Brevo and Resend follow in that order. Resume hosted verification only after remote authorization. A representative performance environment requires separate approval. Keep the original Section 20 targets and follow Section 28 for any new conversation.

## Authorized Gmail SMTP attempt (2026-12-13)

- The user authorized one synthetic message to the configured Gmail `SMTP_USERNAME`. The settings were saved in the ignored root `.env`, which the application loaded in development mode because `env/.env.development` was absent. The sender matched that account, the domain allowlist included it, the queue key validated, and the transport was Gmail port 587 with verified STARTTLS. No credential values, token, private key, or mailbox address were printed or committed.
- The API and worker used the same development configuration, Python 3.12.10 from the existing virtual environment, and one generated migrated schema in the approved `logsbee_email_test` database. A disposable RSA service registration and RS256 JWT authorized one request. The isolated worker had one slot, no retry allowance, and no failover.
- **Pass — API and durable queue.** The request returned HTTP **202** in **185.413 ms** as measured by the loopback HTTP client. An independent PostgreSQL connection found one committed `queued` row with encrypted content and zero attempts before the worker started. Synthetic reference `d18dfe5377c6`, subject `Welcome to LogsBee`, email ID `af8567a7-4c80-4437-9025-38f8e9d6e7bc`.
- **Pass — worker processing and cleanup. Fail — Gmail acceptance.** The worker recorded exactly one `smtp` attempt, with outcome `retryable`. With retries disabled, the email ended in `failed`. The authenticated status API returned 200 and agreed with PostgreSQL on `failed` and one attempt. The payload was deleted. The provider call returned after **3,392.581 ms**, the stored attempt lasted **3,416.593 ms**, and queue creation to terminal status was **5,100.969 ms**, including worker startup. The attempt finished at **14:55:45 IST**. None of those durations is an acceptance measurement.
- **Diagnostic.** Separate non-delivery probes verified Gmail's first EHLO, STARTTLS and encrypted EHLO responses. An authentication-only probe received 250 for encrypted EHLO, then the connection closed during AUTH without a reply. This is consistent with the application's retryable outcome, but the original attempt did not retain a Gmail response code or exact failure phase. The diagnostics did not issue SMTP DATA. The disposable key directory and generated verification schema were removed, and no additional message was submitted.
- **Pending.** Ask the user to check Inbox and Spam for reference `d18dfe5377c6` and report whether it appeared. Investigate the authenticated SMTP disconnect before proposing another send. Obtain separate authorization for any additional test message. Live Gmail acceptance and inbox receipt, then the other providers, remain pending. Local performance optimization stays paused.

## Gmail SMTP authentication investigation (2026-12-13)

- The user confirmed the test never arrived and requested authentication-only diagnostics. The branch started clean at `3e10d7b`. The active local development configuration comes from the ignored root `.env`. The loaded username and password matched that file, no process variable shadowed them, the Gmail sender matched the login, and failover was disabled.
- **Credential configuration needs correction.** The saved value contains internal whitespace and does not have the 16-character ASCII app-password shape even after removing whitespace and invisible formatting characters. Simply removing the spaces does not produce a valid-format app password. Replace `SMTP_PASSWORD` with a newly generated Google app password for the configured Gmail account. Save only the generated code, with display spaces removed, and keep it private. The exact reason the earlier AUTH exchange disconnected is still unconfirmed. [Google app-password instructions](https://support.google.com/mail/answer/185833)
- **Both transport paths passed without credentials.** Port 587 returned 220 for STARTTLS and then 250 for encrypted EHLO. Port 465 completed implicit TLS and returned 250 for encrypted EHLO. Both used TLS 1.3 with certificate and hostname verification and advertised PLAIN and LOGIN. Each port returned 334 for both credential-free AUTH challenges. The deliberate cancellations returned 501 with enhanced status 5.5.2. These tests did not send credentials or issue MAIL, RCPT or DATA, so credential acceptance remains unverified on both ports.
- Python 3.12's standard SMTP login prefers CRAM-MD5, PLAIN, then LOGIN among the methods the server advertises. Of its supported password mechanisms, Gmail advertised PLAIN and LOGIN in these probes, so the current adapter tries PLAIN first. The default PLAIN mechanism can include an initial response. The credential-free challenge tests exercised the server's challenge path without resubmitting the malformed credential. [Python SMTP client documentation](https://docs.python.org/3.12/library/smtplib.html#smtplib.SMTP.login)
- Commit `a8a7f01` makes the SMTP adapter record a redacted `smtp_setup_failed` event with setup stage, exception type, failure kind, and numeric SMTP reply code if present. Authentication disconnects before message submission and SMTP 4xx setup replies are retryable. A 5xx reply or TLS certificate verification failure is permanent. A disconnect during message submission remains ambiguous. Tests cover authentication disconnects, 454 and 535 responses, certificate verification, and credential redaction.
- The provider suite passed **14 tests**. The full suite with PostgreSQL required passed **63 tests** with the existing Starlette TestClient deprecation warning. Ruff formatting and lint passed, and mypy passed for **56 source files**.
- **Awaiting corrected credentials.** Once the replacement is saved, verify it with authentication-only testing. Keep the existing secure transport unless credentialed results justify changing it. Another live message requires separate explicit approval. Performance optimization remains paused.

## Gmail authentication and accepted live message (2026-12-13)

- The user replaced `SMTP_PASSWORD` in the ignored root `.env` and authorized one synthetic welcome email to the configured `SMTP_USERNAME` only after authentication passed. The app loaded the root profile in development mode. The new app password was present in Google's four-group display format. The test removed only those spaces in memory and supplied the same normalized value to the isolated API and worker processes. The saved `.env` was left as configured. Use the unspaced code for regular startup. No credential or recipient value was printed.
- **Pass — credentialed Gmail authentication.** A separate AUTH-only probe on `smtp.gmail.com:587` negotiated verified STARTTLS with TLS 1.3, completed encrypted EHLO, then received SMTP **235** using PLAIN. The probe closed without issuing MAIL, RCPT, or DATA.
- **Pass — API, PostgreSQL and worker.** Both processes used the existing Python 3.12.10 virtual environment and an isolated migrated schema in the approved `logsbee_email_test` database. A disposable RS256 service JWT authorized one welcome request. HTTP **202** returned in **185.020 ms**. An independent PostgreSQL connection saw one committed `queued` row with encrypted content and zero attempts before the worker started.
- **Pass — Gmail SMTP acceptance.** The worker recorded exactly one `smtp` attempt with outcome `accepted`. The authenticated status API returned HTTP 200 and reported `accepted` with one attempt, matching PostgreSQL. The stored encrypted payload was cleared. Retries and failover were disabled for this isolated test. The schema and disposable credentials were cleaned up.
- **Timing.** API submission was **185.020 ms**. The SMTP provider call through Gmail acceptance took **4,235.724 ms**, including SMTP connection setup, TLS, authentication, and submission. The persisted attempt lifetime was **4,272.277 ms**. Total processing from queue creation to recorded acceptance took **6,167.039 ms**, including the durability check and worker startup. Acceptance was recorded at **15:54:38 IST**. These are timings for one live verification message.
- **Pass — inbox receipt and Gmail SMTP live verification.** The user confirmed receipt in the Gmail inbox of `Welcome to LogsBee` with synthetic reference `ed4e46531db3` and email ID `3e3d125d-2948-4384-8724-a5ccea7fd941`. The inbox confirmation is separate from the recorded SMTP acceptance. Additional live messages and the other providers require separate authorization. Performance optimization remains paused.

## Mailjet read-only verification and prepared delivery test (2026-12-13)

- Started on clean `feature/email-service` at `d1debf4`. The ignored root `.env` is the active Mailjet profile. It loads `MAILJET_API_KEY` and `MAILJET_API_SECRET`, selects `EMAIL_PROVIDER=mailjet`, disables failover, and retains the verified Gmail settings. The configured `SMTP_FROM_EMAIL` is the same Gmail address used for SMTP. No real environment file or application code was edited.
- **Pass — API connectivity and key authentication.** An HTTPS Basic-authenticated `GET /v3/REST/sender` using the saved key pair returned **HTTP 200** in **700.3 ms**. Mailjet returned the exact configured sender as **Active**. A separate `GET /v3/REST/dns/{dns_ID}` returned **HTTP 200**, with **SPFStatus=Error** and **DKIMStatus=Error**. This verifies sender activation and identifies an outstanding domain authentication limitation. Mailjet cannot configure SPF or DKIM for consumer Gmail addresses. Only a domain controlled by the sender can be configured with Mailjet's DNS records. No address, keys, sender ID or response body were printed. [Mailjet sender API](https://dev.mailjet.com/docs/api-reference/email-api/categories/sender-addresses-and-domains) · [Mailjet guidance for free webmail senders](https://documentation.mailjet.com/hc/en-us/articles/19308800104091-Why-you-should-avoid-free-webmail-as-a-sender-address)
- **Pass — local preparation.** An offline HTTP mock exercised the real adapter's v3.1 request for one message and verified Basic auth, disabled tracking, attempt UUID correlation through `CustomID`, and response `MessageID` extraction. The isolated loopback API rehearsal used an example-domain address and returned **HTTP 202** in **205.533 ms**. An independent PostgreSQL read verified a committed encrypted queue row with zero attempts. The test ran without a worker or a Mailjet send request and removed the disposable schema. Provider adapter tests passed **14/14** and the PostgreSQL webhook reconciliation regression passed **1/1**.

### Configuration and delivery steps

1. In the ignored development profile, `MAILJET_API_KEY` and `MAILJET_API_SECRET` are the Mailjet API Basic authentication username and password. `EMAIL_PROVIDER=mailjet` selects the HTTP adapter, and `EMAIL_FAILOVER_ENABLED=false` keeps the single test on Mailjet. These settings are already present and verified. [Mailjet API authentication](https://dev.mailjet.com/docs/api-reference)
2. The app uses `SMTP_FROM_EMAIL` and `SMTP_FROM_NAME` as the From address and display name for Mailjet too. The current Gmail address is an active sender in this account. For an authenticated domain, add and validate a sender on a domain you own under the same Mailjet key, then add Mailjet's SPF and DKIM records in that domain's DNS. Use a test-process `SMTP_FROM_EMAIL` override to select that sender while retaining the Gmail SMTP profile. [Sender validation](https://dev.mailjet.com/docs/email-api/senders-domains/sender-validation) · [SPF and DKIM setup](https://dev.mailjet.com/docs/email-api/senders-domains/spf-dkim-validation)
3. **Authorization received.** The user approved one test to the configured Gmail mailbox and the current active Gmail sender despite the SPF and DKIM limitation. The test used a new isolated queue, one worker slot, zero retries and failover disabled. See the live acceptance record below for queue, status, usage and timing evidence.
4. Mailjet reported `sent` for the provider message ID. The application records `accepted`. The recipient separately confirmed inbox receipt. [Mailjet message lookup](https://dev.mailjet.com/docs/email-api/getting-started/retrieve-sent-message)
5. **Deferred — live webhook and reconciliation.** Configure the matching Basic authentication pair `MAILJET_WEBHOOK_USERNAME` and `MAILJET_WEBHOOK_PASSWORD` privately when an approved public HTTPS callback becomes available at `/api/v1/webhooks/mailjet`. For a future callback test, keep the matching isolated attempt available, verify correlation by `CustomID` or `MessageID`, confirm invalid authentication returns 401, and replay the event to check `applied_events=0` and stable status and usage. [Mailjet webhook configuration](https://dev.mailjet.com/docs/email-api/webhooks/webhooks-overview)

The read-only preflight and local rehearsal submitted no external email. Live callback verification remains pending. Performance optimization stays paused.

## Mailjet live acceptance (2026-12-13)

- The user authorized exactly one synthetic welcome email to the Gmail address configured in `SMTP_USERNAME` and approved the active Gmail sender despite the documented SPF and DKIM limitations. The authenticated read-only sender check returned HTTP 200 and reconfirmed that the approved sender was active. The isolated worker used Mailjet only, with one slot, zero retries and automatic failover disabled. Existing Gmail SMTP settings were preserved.
- **Pass — API and durable queue.** A disposable RS256 service token authorized one submission to the local API in the existing Python 3.12.10 virtual environment. The API returned HTTP **202** in **209.569 ms**. An independent connection to the disposable schema in the approved `logsbee_email_test` database found exactly one `queued` row with encrypted content and zero attempts before the worker started.
- **Pass — worker and Mailjet acceptance.** The worker recorded exactly one attempt, number **1**, with provider `mailjet`, outcome `accepted`, and MessageID `576460795525367237`. The authenticated email status API returned HTTP 200 with `accepted` and one attempt, matching PostgreSQL. An authenticated read-only Mailjet message lookup returned HTTP 200, matched the MessageID, and reported `sent`.
- **Pass — usage and payload cleanup.** `GET /api/v1/providers/usage?days=1` returned HTTP 200 and exactly one `mailjet` attempt with outcome `accepted` for the synthetic service. PostgreSQL showed the encrypted payload cleared. The disposable schema and RSA material were removed after verification. No additional message was submitted.
- **Timing.** Loopback API response **209.569 ms**, Mailjet provider call through acceptance **1,105.513 ms**, and total processing from queue creation to recorded acceptance **3,953.668 ms**. The provider call includes HTTPS setup and the request. The total includes the durability check and worker startup. The persisted attempt lifetime was **1,143.581 ms**, and acceptance was recorded at **16:26:25 IST**.
- **Pass — inbox receipt.** The user confirmed receipt of `Welcome to LogsBee`, reference `mailjet-17d4d6ac9978`, email ID `7ad9d721-bb33-4c53-ab45-d3a7e3afd83a`. The application status for the test was `accepted`.
- **Deferred — live webhook.** Wait for an approved public HTTPS callback and matching Basic authentication configuration. Performance optimization remains paused.

## Brevo deferred and Resend verification setup (2026-12-13)

- **Brevo live verification deferred.** The user currently has no Brevo API key. The development profile has no usable `BREVO_API_KEY`. The adapter, environment settings, documentation and automated coverage remain available. Provider selection now skips optional HTTP backups with missing or blank credentials, so the worker and provider status endpoint omit Brevo until a key is configured. Selecting Brevo explicitly as primary still requires the key. Restoring it makes Brevo eligible again in its configured order when failover is enabled.
- **Resend local verification passed.** An offline request fixture checked the Bearer header, sender, recipient, per-attempt idempotency key, `logsbee_attempt` tag and parsed acceptance ID. A credential-free read-only HTTPS request to `api.resend.com/domains` returned HTTP 401, confirming connectivity to Resend. The loaded profile has neither `RESEND_API_KEY` nor `RESEND_WEBHOOK_SECRET`, so credentialed verification and live delivery are pending. No external email was sent, and no real environment file was changed.
- **Regression checks passed.** The provider suite passed 18 tests, including backup ordering, Brevo eligibility with a key, and the explicit primary configuration error without a key. The PostgreSQL-backed suite passed 67 tests with the existing Starlette TestClient deprecation warning. Ruff formatting and lint passed, and mypy passed for 56 source files.
- Gmail SMTP and Mailjet remain available with their existing configuration. Gmail and Mailjet inbox receipt are confirmed. The user also confirmed that no Resend API key is available. Brevo and Resend live delivery remain deferred, alongside live webhooks for all applicable providers. Performance optimization stays paused.

### Resend account and environment setup

1. In the Resend dashboard, choose a sender. For a sender on a domain you control, open **Domains**, add the domain or subdomain, publish the DNS records Resend provides and wait for **Verified**. For a personal setup test without a verified domain, use `onboarding@resend.dev`. Resend restricts that sender to the email address associated with your Resend account. [Verified domains](https://resend.com/docs/dashboard/domains/introduction) · [Test sender restriction](https://resend.com/docs/knowledge-base/403-error-resend-dev-domain)
2. Open **API Keys**, choose **Create API Key**, name the key for this local test and choose **Sending access**. Scope it to the verified sending domain when using your own domain. Save the generated token privately as `RESEND_API_KEY` in the existing ignored `.env` or development override. That key authenticates outbound Resend requests. The current shared provider selection and the saved Gmail and Mailjet settings can stay as configured. [Resend API key permissions](https://resend.com/changelog/new-api-key-permissions)
3. After the user authorizes one recipient, start only the isolated test processes with `EMAIL_PROVIDER=resend`, `SMTP_FROM_EMAIL` set to the chosen Resend sender, `EMAIL_ALLOWED_RECIPIENT_DOMAINS` set to the approved recipient's domain, `EMAIL_FAILOVER_ENABLED=false` and `EMAIL_MAX_RETRIES=0`. The process overrides preserve the shared sender and provider settings. Verify HTTP 202, the committed encrypted row, the Resend acceptance ID, attempt history, usage and payload cleanup, then ask for inbox confirmation.
4. For the separate live webhook check, register an approved HTTPS endpoint at `/api/v1/webhooks/resend` and subscribe to relevant delivery events. Save the endpoint's signing secret as `RESEND_WEBHOOK_SECRET` in the ignored profile. It is separate from the send key and is used to verify incoming callbacks. Live sending does not require this secret. [Resend webhook signing instructions](https://resend.com/docs/webhooks/verify-webhooks-requests)

## Final implementation and verification report

### Provider and startup verification

| Provider | Live verification | Local fixture verification |
| --- | --- | --- |
| Gmail SMTP | **Passed.** Gmail accepted the authorized message and the user confirmed inbox receipt for `ed4e46531db3`. | SMTP connection reuse, credential-safe failure diagnostics, and preservation of ambiguous delivery outcomes. |
| Mailjet | **Acceptance and inbox receipt passed.** Mailjet reported `sent` for MessageID `576460795525367237` and the user confirmed inbox receipt for `mailjet-17d4d6ac9978`. The Gmail test sender lacked Mailjet SPF and DKIM alignment. | Basic authentication, attempt reconciliation to `accepted`, mismatched ID rejection, and callback replay handling. |
| Brevo | **Deferred.** API key unavailable. | Adapter request and acceptance parsing, Bearer-authenticated callback reconciliation to `delivered`, mismatched ID rejection, and replay handling. |
| Resend | **Deferred.** API key unavailable. | Adapter request and acceptance parsing, signed callback reconciliation, wrong-body and expired-signature rejection, replay handling, and recipient suppression. |

All live webhooks are **deferred** until an approved public HTTPS endpoint and matching secrets are available. The earlier startup checks used disposable credentials and empty queues. Provider eligibility, switching and worker heartbeat passed with fixture and missing optional keys. The primary HTTP provider still requires its API credentials. No email was sent during the final repository review.

### Implementation and security

- The API and separate worker use PostgreSQL for durable encrypted submissions, attempt history, provider usage, callback reconciliation, circuit state, suppression and retention. Existing service registration and RS256 authorization preserve product scope. Existing tests cover key rotation and revocation, service activation, rate limiting, encrypted payload cleanup and key rotation, durable idempotency, and queue recovery. The Phase 9 inventory records the repository layout, endpoints, tables and startup commands.
- Targeted provider, callback and failover verification passed **12 tests**. Trusted fixture callbacks reconciled ambiguous attempts for Mailjet and Brevo. Missing authentication, mismatched IDs and replays were rejected or ignored as applicable. The signed Resend test rejected a modified body and an expired signature. The failover test moved to the backup after a known retryable rejection and made no backup attempt after an ambiguous result. All of these outcomes were simulated locally.
- The earlier baseline at `5a6385d` passed **67 non-performance tests** with **83%** application coverage. The final repository review and its verification results are recorded below.

### GitHub Actions

The workflow uses `pull_request` and `workflow_dispatch`, read-only contents permission, pinned checkout and setup actions, Python 3.12 and an isolated PostgreSQL 17 service. It checks formatting, lint, types, migrations and schema drift, runs the required PostgreSQL regression with coverage and audits the installed dependencies. Performance benchmarks are excluded from this run. See Publication and hosted verification for the hosted result.

### Performance targets and remaining work

| Original target | Recorded evidence |
| --- | --- |
| Submission and status API p95 below 100 ms | At 100 concurrent warm requests, the recorded p95 values were **4,149.6 ms** for submission and **4,041.2 ms** for status. Paced status met the target in two dedicated 25 requests/second cases. Burst targets remain open. |
| Durable insertion below 50 ms | In the warm 100-request cases, **27/300** single submissions and **5/300** bulk submissions met or equaled 50 ms. Consistent performance under load remains open. |
| Idle worker activation below 100 ms | Controlled post-commit wake-up took about **64–73 ms**. The dedicated congestion check took **131.35 ms** from submission start to mock provider start. |
| Provider acceptance typically within 1–3 seconds | Single live calls measured **4.236 s** for Gmail and **1.106 s** for Mailjet. Brevo and Resend live acceptance timings are deferred. |

Further optimization and representative runtime benchmarking remain paused. Gmail SMTP and Mailjet live-send verification is complete. Brevo and Resend live verification is deferred while keys are unavailable. Live webhook verification awaits an approved public HTTPS endpoint. Every additional email requires explicit recipient authorization.

## Final repository review (2026-12-13)

- Reviewed `feature/email-service` from clean checkpoint `5a6385d`, including the requirements above, runtime code, provider adapters, automated tests, migrations, operational commands, tracked examples and workflow. The implementation inventory remains in Phase 9. All four provider implementations and their automated tests are present, alongside the test-only mock. No new database revision or public API route was required.
- Maintenance previously used the local development DSN even when the process selected production. It now uses the validated production profile in production, retains the guarded loopback target in development, and rejects test mode for this CLI. The runtime mode is determined by the process selector. Application and Alembic database engines now hide bound parameters.
- SMTP now requires TLS before authenticating. Temporary SMTP recipient rejections are retryable when every recipient was rejected with a 4xx response. Mixed or permanent rejections stay permanent, and an interrupted submission still stops automatic retry and failover as `delivery_unknown`. Removed an unused worker reference and a duplicate development dependency declaration.
- Verified the ignored `.env` development profile and legacy `env/.env` test profile using variable names and validation only. `env/.env.development`, `env/.env.test`, and `env/.env.production` are absent. The development override is optional, the legacy test profile supplies the test URL, and the production profile remains unconfigured. The root example covers all 55 application settings. Profile examples document overrides and the test URL. The root example includes a commented Compose password setting. The private files were left intact. `APP_HOST`, `APP_PORT`, and `LOG_LEVEL` remain reference values for the documented launcher and logs. The database pool stays fixed at 10 base plus 20 overflow connections per application process.
- The Git worktree and reachable history scan found no active secret candidates, private key files or tracked private environment files. A credential-shaped loopback DSN preset appears in historical examples and initial defaults. It is retired, absent from the current tree and differs from the configured local database credentials. Added ignore coverage for private dotenv variants, `.pgpass` and common private key containers.

### Verification performed on the existing Python 3.12.10 environment

| Check | Observed result |
| --- | --- |
| `python -m pytest -q --require-postgres -m "not performance" --cov=app --cov-report=term --basetemp .pytest_cache/final-review-regression` | **72 passed**, **84%** application coverage, **4** performance cases deselected. One existing Starlette TestClient deprecation warning. The first run hit a Windows temp-directory access error for the new dotenv fixture. A repository-local temporary path resolved it. |
| `python -m ruff format --check .`, `python -m ruff check .`, `python -m mypy app scripts main.py` | **Passed.** Ruff checked formatting for 75 files. mypy checked 56 source files. |
| `python -m pip install --dry-run --no-index --disable-pip-version-check -r requirements-dev.txt`, `python -m pip check`, `python -m pip_audit --local --progress-spinner off --cache-dir .pytest_cache/pip-audit` | **Passed** in the existing environment. Installed requirements were satisfied with no broken dependencies or known vulnerabilities reported by PyPI. A clean Linux installation remains for hosted CI. |
| Guarded development/test revision checks and `python -m alembic check` in both modes | Both existing local databases are at `0005_service_request_limits` with **no Alembic-detected schema drift**. A disposable test schema passed upgrade, downgrade to base, re-upgrade, and drift verification. No existing schema was downgraded. |
| API, worker and credential commands | **Passed** with a disposable key, loopback Uvicorn and an empty isolated PostgreSQL schema. `health`, `ready`, `docs`, and `openapi.json` returned 200. Email history and metrics enforced authentication and responded to the scoped RS256 token. Provider status listed the mock, the worker wrote its heartbeat, and the queue and attempt tables stayed empty. The temporary key and schema were removed. Browser Swagger authorization is still unverified. |
| `python -m app.jobs.email_maintenance cleanup` and `python -m app.jobs.email_maintenance rotate` | Both passed as dry runs on `logsbee_email`. Each acquired its advisory lock and selected zero records. Production database selection passed a test fixture. An actual production maintenance invocation remains unverified. |
| README, Compose and workflow | README PowerShell blocks and the Linux setup shell block parsed, as did workflow shell blocks and both YAML files. Windows startup and maintenance commands ran locally. Docker startup and Linux execution remain unverified. Hosted Actions are pending. |

### Remaining production requirements and known limits

- Approve a production provider and verify the sending domain, SPF, DKIM and DMARC. The confirmed Mailjet message used the approved Gmail test sender and does not verify a production domain. Provide the PostgreSQL role and verified TLS trust, the shared AES key ring and stable index key, and the chosen provider credentials through the production secret store. Provision scoped RS256 callers and register public keys. Confirm secrets and verified TLS in the deployed environment, including backups and key retention.
- Verify live callbacks on an approved public HTTPS endpoint with matching provider credentials. Keep a correlatable attempt available to check acceptance, replay handling, reconciliation and suppression. Complete live Brevo or Resend verification only if that provider is intended for use and its key becomes available. Keep automatic production failover disabled until each intended provider and fallback path is verified with explicit authorization.
- Configure production process supervision for the API and worker, monitoring and alerts for worker heartbeat, old queue items and circuit state, and a scheduler for independent maintenance. The readiness endpoint checks database access and the queue table. It does not verify worker readiness or provider credentials. Protect private routes and operational probes through the deployment network and proxy policy.
- Failed emails retain terminal metadata and their attempt history. Unresolved delivery stays in `delivery_unknown` for reconciliation, with no operator API for resolving SMTP ambiguity. Establish an operator procedure for these records before rollout. The service stores delivery and webhook event history. It has no separate administrative audit log or audit-log retention job.
- OpenAPI builds and the automated suite checks representative response contracts. Endpoint-specific success examples and field descriptions are uneven, and a full browser review remains open. A deployment will also need a representative performance run or explicit acceptance of the documented latency gaps. Performance optimization stays paused.

### Publication and hosted verification

- On 2026-12-13 the user approved publication of `feature/email-service` and creation of a draft pull request against `main`. Verified clean local HEAD `6205da9cf3f8b545d86dc458ba8367176c436592` and both `origin` URLs, then pushed the feature branch and verified the published SHA. `main` was at `8d484d029a416e76cc934d6818c0af6a8b1609e7`.
- Before pushing, scanned 89 tracked files and 305 reachable Git blobs, along with the reachable path list and commit messages. No active credentials, private keys, or private environment files were found. The retired value in the initial development defaults was a loopback placeholder. It differs from the configured development and test credentials. Read-only role checks confirmed its historical role cannot log in to either configured PostgreSQL instance. No secret value was printed.
- Opened a draft from `feature/email-service` into `main`. The `pull_request` trigger started hosted verification automatically. [Draft pull request #1](https://github.com/Onkar2104/logsbee-email-service/pull/1)
- **Hosted verification passed** for PR head `6205da9cf3f8b545d86dc458ba8367176c436592`. The Linux runner installed dependencies in a fresh Python 3.12 virtual environment. Ruff formatting and lint passed, mypy checked 56 source files, PostgreSQL 17 migrated to `0005_service_request_limits`, Alembic detected no schema drift, and `pip check` found no broken requirements. The regression suite passed **72 tests** with **84%** coverage and **4** performance tests deselected. The existing Starlette TestClient deprecation warning remained. The installed dependency audit reported no known vulnerabilities. [Hosted Actions run](https://github.com/Onkar2104/logsbee-email-service/actions/runs/49113485287) · [Verification job](https://github.com/Onkar2104/logsbee-email-service/actions/runs/49113485287/job/151078385838)
- The PR remains draft for review. Brevo and Resend live testing and live webhook verification remain deferred. Performance optimization stays paused. Any merge, production deployment or new live message requires separate approval.
