# LogsBee Email Service â€” Complete Development Instructions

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

## 3. Virtual environment â€” mandatory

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

## 5. Naming conventions â€” mandatory everywhere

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
â”œâ”€â”€ app/
â”‚   â”œâ”€â”€ api/
â”‚   â”œâ”€â”€ core/
â”‚   â”œâ”€â”€ database/
â”‚   â”œâ”€â”€ models/
â”‚   â”œâ”€â”€ schemas/
â”‚   â”œâ”€â”€ services/
â”‚   â”œâ”€â”€ providers/
â”‚   â”‚   â”œâ”€â”€ base.py
â”‚   â”‚   â”œâ”€â”€ mailjet.py
â”‚   â”‚   â”œâ”€â”€ brevo.py
â”‚   â”‚   â”œâ”€â”€ resend.py
â”‚   â”‚   â”œâ”€â”€ smtp.py
â”‚   â”‚   â””â”€â”€ mock.py
â”‚   â”œâ”€â”€ workers/
â”‚   â”‚   â””â”€â”€ email_worker.py
â”‚   â”œâ”€â”€ jobs/
â”‚   â””â”€â”€ templates/
â”‚       â”œâ”€â”€ logsbee/
â”‚       â”œâ”€â”€ docsbee/
â”‚       â””â”€â”€ shared/
â”œâ”€â”€ alembic/
â”œâ”€â”€ tests/
â”œâ”€â”€ scripts/
â”œâ”€â”€ env/
â”‚   â”œâ”€â”€ .env.development
â”‚   â”œâ”€â”€ .env.development.example
â”‚   â”œâ”€â”€ .env.production
â”‚   â””â”€â”€ .env.production.example
â”œâ”€â”€ .github/
â”‚   â””â”€â”€ workflows/
â”œâ”€â”€ .env
â”œâ”€â”€ .env.example
â”œâ”€â”€ .gitignore
â”œâ”€â”€ alembic.ini
â”œâ”€â”€ pyproject.toml
â”œâ”€â”€ requirements.txt
â”œâ”€â”€ requirements-dev.txt
â”œâ”€â”€ docker-compose.yml
â”œâ”€â”€ main.py
â”œâ”€â”€ DEVELOPMENT_HANDOFF.md
â””â”€â”€ README.md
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

- 200 â€” Success
- 201 â€” Resource created
- 202 â€” Request accepted
- 400 â€” Invalid request
- 401 â€” Authentication failed
- 403 â€” Permission denied
- 404 â€” Resource not found
- 409 â€” Conflict
- 422 â€” Validation error
- 429 â€” Rate limit exceeded
- 500 â€” Internal server error
- 503 â€” Service unavailable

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

## 19. Environment files â€” mandatory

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
| Provider acceptance    | Typically 1â€“3 seconds, provider-dependent |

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

## 24. README.md â€” mandatory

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

### Phase 1 â€” Project initialization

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

### Phase 2 â€” Database and authentication

- Implement database models.
- Create migrations.
- Implement service clients and public keys.
- Implement RS256 JWT authentication.
- Implement product-level permissions.
- Implement typed API response foundation.
- Run tests.

### Phase 3 â€” Email providers

- Implement provider interface.
- Implement Mailjet.
- Implement Brevo.
- Implement Resend.
- Implement SMTP.
- Implement mock provider.
- Implement provider error classification.
- Run provider tests.

### Phase 4 â€” Email queue and worker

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

### Phase 5 â€” Templates and branding

- Implement template rendering.
- Implement shared email components.
- Implement LogsBee templates.
- Implement DocsBee templates.
- Implement template versioning.
- Implement template preview.
- Run template tests.

### Phase 6 â€” Email APIs and delivery management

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

### Phase 7 â€” Security and maintenance

- Implement AES-256-GCM encryption.
- Implement encryption key rotation.
- Implement sensitive payload deletion.
- Implement 90-day log retention.
- Implement maintenance jobs.
- Implement rate limiting.
- Implement security protections.
- Run security and retention tests.

### Phase 8 â€” Monitoring and performance

- Implement structured logs.
- Implement performance timing.
- Implement Prometheus metrics.
- Implement worker heartbeat.
- Optimize database queries.
- Run automated load tests.
- Fix identified performance issues.

### Phase 9 â€” Final verification and documentation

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

## 28. Context window management and development handoff â€” mandatory

Use the Codex VS Code extension for continuous, phase-wise development. Do not require Codex CLI, automated session orchestration or separate development tracking files.

### 28.1 Single persistent handoff file

Create `DEVELOPMENT_HANDOFF.md` in the repository root at the beginning of Phase 1, after verifying the repository and feature branch, before substantial implementation work.

Store the complete approved requirements from Sections 1â€“28 in a clearly separated requirements section of this file. Preserve all requirements, examples, acceptance criteria and restrictions, including those not yet implemented. Keep a separate, concise progress section in the same file. Do not replace the requirements with a lossy summary when updating progress.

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

When context usage reaches approximately 75â€“80% of the available window, if that information is accessible, or when you anticipate insufficient context for the next task:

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


---

# Progress checkpoint

## Current state — 13 December 2026

- Branch: `feature/email-service`. Phase 5 checkpoint `ef3f472` and Phase 4 checkpoint `b769d2b`. The verified Phase 6 API checkpoint commit contains this update.
- Python: 3.12.10 in the existing `.venv`. Use `.\.venv\Scripts\python.exe` and the matching tool executables.
- Phase 6 email APIs are implemented and verified at this checkpoint. Continue Phase 6 with provider delivery management. Existing-server migration and test commands still need valid local URLs.
- Phase 1 delivered FastAPI startup, `/health`, `/ready`, async SQLAlchemy, and Alembic. Phase 2 delivered the credential models, RS256 verification and local scripts. Key cache, activation/revocation workflow, token limits, and typed errors still need refinement. Phase 3 delivered Mailjet, Brevo, Resend, SMTP, and mock adapters with pacing and HTTP client reuse. Live provider delivery remains unverified.

## Local PostgreSQL and Phase 4

- The user has created the development database `logsbee_email` and test database `logsbee_email_test` on their existing local server. It responded at loopback port 5432. PostgreSQL rejected the credentials in the ignored root `.env`. A dedicated `TEST_DATABASE_URL` was absent.
- `DATABASE_URL` is resolved from the shell, selected environment file, then root `.env`. Tests use only `TEST_DATABASE_URL` from the shell or ignored `env/.env.test`. The checked-in `env/.env.test.example` and README provide the format and commands. No credentials were added to tracked files.
- `scripts/local_database.py` checks the selected local URL and the database name returned by PostgreSQL before changing schema. Its `development upgrade` and `test upgrade` actions remain to be run on the user's server after the URLs are configured.
- Alembic head is `0002_email_queue`. `0001_service_credentials` creates `service_clients` and `service_public_keys`. `0002_email_queue` adds `queued_emails`, `email_attempts`, and `worker_heartbeats`.
- `app/services/email_queue.py` implements encrypted submissions, concurrent idempotency, priority claims with SKIP LOCKED, scheduling, expiration, cancellation, attempt history, retry backoff, and lease recovery. Abandoned claims with a started provider attempt end as `delivery_unknown`. Reconciliation via authenticated provider events remains pending.
- `app/workers/email_worker.py` runs independently with LISTEN/NOTIFY, polling, configurable concurrency, critical capacity reservation, leases, heartbeat, and graceful shutdown. Failed, expired, cancelled, and accepted payloads are cleared. Key rotation and retention are pending in Phase 7.
- New settings include `EMAIL_WORKER_POLL_SECONDS`, `EMAIL_WORKER_LEASE_SECONDS`, `EMAIL_WORKER_HEARTBEAT_SECONDS`, `EMAIL_RETRY_INITIAL_SECONDS`, `EMAIL_RETRY_MAX_SECONDS`, and the required queue encryption key `EMAIL_ENCRYPTION_KEY`.

## Actual verification

- PostgreSQL 17, disposable localhost instance, only `logsbee_email_test`. The standard pg_ctl startup failed with a Windows restricted token error. Starting the PostgreSQL executable directly worked. The temporary instance was stopped after verification.
- `python -m scripts.local_database test upgrade` on the disposable instance applied both revisions and reported `0002_email_queue`.
- `python -m pytest -q --require-postgres` against the disposable instance passed **30 tests**, including six PostgreSQL cases. Test schemas were created and cleaned up only inside the guarded test database. One existing Starlette/httpx deprecation warning remains.
- With no test URL, `python -m pytest -q` passed 24 unit tests with six PostgreSQL tests skipped. Ruff passed, mypy passed for 38 source files, and Alembic offline SQL generation passed.
- Existing-server connectivity has not been authenticated. No migration was applied to either database on that server. No other LogsBee database was changed.

## Next task and remaining acceptance work

1. Continue Phase 6 by adding a circuit breaker, provider usage and health tracking, and safe failover. Start in `app/providers/` and `app/workers/email_worker.py`. Persist each provider attempt separately and quarantine ambiguous responses. Then add authenticated provider webhook reconciliation, suppression, provider endpoints, and complete Swagger response examples.
2. Add PostgreSQL and mocked provider coverage for the remaining Phase 6 cases. Run pytest with `--require-postgres`, Ruff and mypy before the next phase.
3. Finish Phase 7 encryption rotation, protection and retention maintenance, Phase 8 monitoring and performance tests, and Phase 9 CI, documentation and final verification.
4. When corrected URLs are saved, run the four guarded check/upgrade commands in README and `python -m pytest -m postgres --require-postgres -q` against the user's separate test database. Do not enter credentials into tool arguments or handoff notes.
5. Continue using this file and the exact continuation prompt in Section 28.4. No merge or deployment has occurred.

## Phase 5 templates and branding

- `app/services/email_templates.py` implements 11 templates each for LogsBee and DocsBee. English version 1 is available through the shared Jinja layouts in `app/templates/shared/`. Both HTML and plain text are supported. Untrusted HTML is escaped, links require HTTPS, and OTP variables and expiry durations are validated. Product branding names, hex colors and optional HTTPS logo URLs are configurable.
- `GET /api/v1/templates` and `POST /api/v1/templates/preview` use the caller's signed product and `template:read` permission. Preview responses prohibit caching and do not enqueue an email. Unified API response contracts and error examples are pending in Phase 6.
- Pytest passed **34 tests** against the disposable `logsbee_email_test` with both migrations applied, including all existing PostgreSQL tests. Without a test URL, 28 passed and six skipped. Ruff and mypy passed (40 source files).

## Phase 6 email API checkpoint

- Implemented `POST /api/v1/emails/send` and `/bulk`, `GET /api/v1/emails` and `/{email_id}`, and `POST /api/v1/emails/{email_id}/cancel` and `/retry`. Submission responds with HTTP 202 after commit. Status pagination uses a cursor and routes constrain reads and updates to the authorized product and client.
- Added typed success and error envelopes for email routes, validation and database error handling, and stricter signed JWT lifetime checks. OTP requests get critical priority and require explicit expiration. Manual retry advances an eligible existing retry with retained ciphertext. A terminal email requires a fresh authorized request.
- The test suite covers the new API flow against migrated PostgreSQL using a mock provider and temporary test schema. Latest result: **35 passed** on the disposable `logsbee_email_test` database, including seven PostgreSQL cases. With no test URL, 28 passed and seven skipped. Ruff passed and mypy reported no issues in 41 source files, with the existing Starlette/httpx test warning.
- User's existing server still rejects the configured development login. `env/.env.test` remains absent. No migrations were applied to the user's two databases. Recheck both URL configurations when the user has saved them.
- This is a Phase 6 subtask checkpoint. Safe failover, circuit breaker persistence, provider status/usage, provider event authentication and replay protection, suppression, metrics, retention and final verification remain. Start with provider selection and per-attempt state as described above.
