# LogsBee Email Service

Standalone email API and PostgreSQL-backed delivery queue for LogsBee products. The API accepts and persists requests; a separate worker delivers them through the configured provider.

## Requirements

- Python 3.12
- PostgreSQL 14 or later (database name: `logsbee_email`)
- Docker is optional; it is only used for the local PostgreSQL and Mailpit examples.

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
Copy-Item .env.example .env
```

The selected interpreter must be Python 3.12 and its path must be under `.venv`. Never put real credentials in `.env.example` or commit `.env`.

## Local PostgreSQL

Use two separate database roles when possible. Grant the development role access to
`logsbee_email` and the integration test role access to `logsbee_email_test`. The migration
role needs permission to create tables and indexes. The test role also needs permission to
create a temporary test schema in its database.

- Set `DATABASE_URL` in the ignored root `.env` or `env/.env.development`. Use
  `postgresql+psycopg://<role>:<password>@127.0.0.1:5432/logsbee_email`.
- Copy `env/.env.test.example` to the ignored `env/.env.test` and set `TEST_DATABASE_URL`
  with the same URL format and the database name `logsbee_email_test`.
- Percent-encode reserved characters in the credentials, for example `@` as `%40`, `#`
  as `%23`, and `%` as `%25`. Edit the files locally to keep URLs out of shell history.

For the API and worker, process environment variables override the selected `env/.env.*` file,
which overrides the root `.env`. Set the process variable `APP_ENVIRONMENT=production` to
select `env/.env.production`. In test mode the app uses `TEST_DATABASE_URL` only, from the
process environment or `env/.env.test`. The local database command requires the corresponding
URL explicitly and verifies the target reported by PostgreSQL before applying a migration.

```powershell
.\.venv\Scripts\python.exe -m scripts.local_database development check
.\.venv\Scripts\python.exe -m scripts.local_database development upgrade
.\.venv\Scripts\python.exe -m scripts.local_database test check
.\.venv\Scripts\python.exe -m scripts.local_database test upgrade
.\.venv\Scripts\python.exe -m pytest -m postgres --require-postgres -q
```

## Start the API

```powershell
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8090 --loop app.core.event_loop:create_event_loop
```

Open Swagger at `http://127.0.0.1:8090/docs`. Liveness is at `/health`; readiness is at `/ready`.

## Start the worker

Generate a 32-byte key with Python and paste the result directly into
`EMAIL_ENCRYPTION_KEY` in your ignored development environment file. Keep the key
available while any queued emails encrypted with it remain.

```powershell
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(32) + '=')"
.\.venv\Scripts\python.exe -m app.workers.email_worker
```

## Development status

This repository is being implemented in phases. The health API and configuration foundation are available first; queue submission, authentication, providers, and worker commands will be documented as those features land. See [DEVELOPMENT_HANDOFF.md](DEVELOPMENT_HANDOFF.md) for the complete approved requirements and verified progress.

