# TeamDesk API

Role-based workspace and task management backend built with **FastAPI**, **SQLAlchemy 2.x**, **Pydantic v2**, and **Alembic**.

> **Status:** Milestone 2 complete — backend architecture, configuration, SQLAlchemy foundation, centralized logging, exception handling, and `GET /health`. Authentication, workspaces, and tasks are implemented in subsequent milestones.

## Project Structure

```text
TeamDesk/
├── app/
│   ├── api/v1/          # API v1 route modules (upcoming milestones)
│   ├── core/
│   │   ├── config.py    # Pydantic Settings environment configuration
│   │   ├── database.py  # SQLAlchemy 2.x engine, sessions, SQLite FK pragma
│   │   ├── exceptions.py# AppError hierarchy & JSON exception handlers
│   │   └── logging.py   # Centralized logging setup
│   ├── models/          # SQLAlchemy ORM models (upcoming milestones)
│   ├── schemas/         # Pydantic schemas (upcoming milestones)
│   ├── repositories/    # Data-access repositories (upcoming milestones)
│   ├── services/        # Business logic services (upcoming milestones)
│   └── main.py          # FastAPI app factory & GET /health
├── alembic/versions/    # Database migrations (upcoming milestones)
├── tests/
│   ├── conftest.py
│   └── test_health.py
├── scripts/
├── .env.example
├── .gitignore
├── pyproject.toml
└── requirements.txt
```

## Setup & Local Startup

### 1. Create a virtual environment and install dependencies

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

(On Linux/macOS, activate with `source .venv/bin/activate`.)

### 2. Configure environment variables

Copy `.env.example` to `.env` and supply a strong random `JWT_SECRET_KEY`:

```powershell
Copy-Item .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Never commit `.env` or real secrets.

### 3. Start the development server

```powershell
uvicorn app.main:app --reload
```

- Health check: `http://127.0.0.1:8000/health`
- Swagger UI: `http://127.0.0.1:8000/docs`
- ReDoc: `http://127.0.0.1:8000/redoc`

## Running Tests

```powershell
python -m pytest
```

## Authorization (RBAC)

TeamDesk enforces server-side Role-Based Access Control in `app/core/authorization.py`:

- **Supported roles:** `ADMIN`, `MEMBER` (default on registration).
- **Authentication vs Authorization:**
  - `401 Unauthorized` (`WWW-Authenticate: Bearer`): missing, malformed, expired, invalid, or revoked JWT, or deleted/inactive user.
  - `403 Forbidden`: authenticated user whose current database role lacks permission.
- **Default-deny:** roles are always read from the authenticated database `User` record (never from JWT claims or client request bodies). Missing or unrecognized roles are denied.
- **Reusable dependencies:** future protected routes use `Depends(require_admin)` or `Depends(require_roles(Role.ADMIN, Role.MEMBER))`, both built on `get_current_active_user`.

## Workspace Access Policy

- All `/api/v1/workspaces` endpoints require an authenticated, active user (`401` otherwise).
- **Non-existent or inaccessible workspace IDs** return **`404 Not Found`** so private workspace existence is never leaked.
- **Global `ADMIN` role does not bypass workspace isolation** — an `ADMIN` without ownership or membership receives `404 Not Found`.
- **Non-owner workspace members** can read workspace details (`GET`), but receive **`403 Forbidden`** on `PATCH` and `DELETE`.
- **Workspace owners** can read, update, and delete their workspace; creation atomically adds the owner's `ADMIN` membership.
