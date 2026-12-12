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

## Start the API

```powershell
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8090 --reload
```

Open Swagger at `http://127.0.0.1:8090/docs`. Liveness is at `/health`; readiness is at `/ready`.

## Development status

This repository is being implemented in phases. The health API and configuration foundation are available first; queue submission, authentication, providers, and worker commands will be documented as those features land. See [DEVELOPMENT_HANDOFF.md](DEVELOPMENT_HANDOFF.md) for the complete approved requirements and verified progress.

