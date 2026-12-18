# Campus Utilities Metering

A FastAPI, React and PostgreSQL application for campus utility meters and readings, building for MAHE Manipal. The React js frontend supports reference management, QR-based and manual reading entry, CSV imports, and dashboard views.

## Architecture

![Application architecture](docs/Untitled%20diagram-2026-12-18-133244.png)

## Reproduce locally

Requirements: Python 3.10+, Docker Compose, and Node.js 20.19+ or 22.12+ for frontend work.

1. Configure local credentials and a JWT secret:

   ```powershell
   Copy-Item .env.example .env
   ```

   Edit `.env`; use unique database passwords and a random JWT secret of at least 32 bytes.

2. Start PostgreSQL, install dependencies, and apply migrations:

   ```powershell
   docker compose up -d postgres
   python -m pip install -r requirements-dev.txt
   alembic upgrade head
   ```

3. Create an administrator and start the API:

   ```powershell
   python -m mahe_metering.cli create-admin --name "Campus Administrator" --username admin --email admin@example.edu
   uvicorn mahe_metering.api.main:app --reload
   ```

   API documentation: <http://127.0.0.1:8000/docs>. The API prefix is `/api/v1`.

4. In another terminal, run the frontend from `frontend/`:

   ```powershell
   npm ci
   npm run dev
   ```

   Open <http://127.0.0.1:5300>. Vite proxies API requests to port 8000 by default.

## Tests and build

Run the API and database integration tests from the repository root, with PostgreSQL running and `.env` configured:

```powershell
pytest
```

Build the frontend from `frontend/`:

```powershell
npm run build
```
