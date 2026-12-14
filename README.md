# Campus Utilities Metering

A FastAPI and PostgreSQL service for campus electricity and water meter data. The API supports authenticated users, sites, meters, readings, CSV imports, and meter QR codes.

The frontend uses plain HTML, JavaScript, and CSS, served and bundled with Vite; it does not use React. It provides sign-in, role-gated user and reference management, manual and QR-based reading entry, printable QR labels, and a dashboard backed by the API. Phase 4 reference setup, reading entry, and dashboard features are implemented. Live integration verification against a running local database and API remains pending.

## Local database

Copy `.env.example` to `.env`, then set distinct local passwords for the database owner, application role, and migration role. Generate a JWT signing secret of at least 32 bytes; keep `.env` private. If a password contains URL-reserved characters, percent-encode it in the database URLs. The sample port is `5434`; change `POSTGRES_PORT` and both database URL ports together if needed.

```powershell
Copy-Item .env.example .env
notepad .env
docker compose up -d postgres
docker compose ps
```

The Compose database uses `mahe_owner` for ownership, `mahe_migrator` for Alembic, and `mahe_app` for application queries. Initialization scripts run only when PostgreSQL first initializes an empty data volume.

## Install, migrate, and run

```powershell
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
python -m mahe_metering.cli create-admin --name "Campus Administrator" --username admin --email admin@example.edu
uvicorn mahe_metering.api.main:app --reload
```

To recover an existing admin account, run `python -m mahe_metering.cli reset-admin-password`. It lists admin usernames, lets you select one when there are multiple, and prompts for a new password without echoing it. You can pass `--username USERNAME` to select an account directly. The database must be running and `.env` must point to it. Password reset does not revoke already-issued access tokens; those expire normally.

The API docs are at `http://127.0.0.1:8000/docs`. `GET /health` is a liveness check; `GET /health/ready` checks PostgreSQL and returns 503 when unavailable. Application endpoints use the `/api/v1` prefix. Obtain a JWT from `POST /api/v1/auth/token` with form fields `username` and `password`.

Administrators manage users, sites, meter types, and meters, and can prepare printable QR labels for meters. Administrators and operators can create, update, and import readings. Readings can be entered manually or from a meter QR scan; raw Cloud Vision JSON can also be attached. Authenticated users can read campus data, including dashboard summaries. CSV imports require `site_code,meter_number,reading_value,reading_unit,reading_timestamp`; each batch is validated and committed atomically. Raw Cloud Vision response JSON is stored with the reading.

## Frontend development

With Node.js 20.19+ or 22.12+ installed, run these commands in `frontend/`:

```powershell
npm ci
npm run dev
npm run build
```

The Vite development server runs at `http://127.0.0.1:5300` and proxies `/api/v1` to `http://127.0.0.1:8000` by default. Set `VITE_API_PROXY_TARGET` in `frontend/.env.local` to use another API address. The production build is written to `frontend/dist/`.
