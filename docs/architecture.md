# Application architecture

```mermaid
flowchart LR
    User[Campus user\nAdmin / Operator / Reader]
    Browser[Browser\nPlain HTML, CSS, JavaScript]
    Vite[Vite dev server\nStatic frontend + /api/v1 proxy]
    API[FastAPI application\nRoutes, Pydantic schemas, auth and role checks]
    ORM[SQLAlchemy\nModels and database sessions]
    DB[(PostgreSQL 17\nSites, meters, users, readings)]
    Migrations[Alembic migrations]
    CLI[Admin CLI\nCreate/reset admin]
    OCR[Optional OCR client\nOutside this application]

    User --> Browser
    Browser -->|HTML, CSS, JS| Vite
    Browser -->|HTTPS/JSON, JWT bearer token\n/api/v1| Vite
    Vite -->|Development proxy| API
    Browser -.->|Production: serve static assets\nand call API directly| API
    API --> ORM
    ORM -->|PostgreSQL connection\napplication role| DB
    Migrations -->|Schema changes\nmigration role| DB
    CLI -->|Admin account operations\napplication database config| ORM
    OCR -.->|Client may submit reading/OCR data| Browser
    Browser -.->|Optional raw OCR response upload| API
    API -.->|Stores OCR fields and response JSON| DB
```

The browser application provides sign-in, reference-data management, meter and QR workflows, reading entry, CSV import, and dashboard views. The API validates requests and enforces JWT authentication and role permissions. Reading records can include OCR values and a raw response payload; OCR processing itself is external to this repository.

In local development, Vite serves the frontend and proxies `/api/v1` requests to FastAPI. PostgreSQL runs as the `postgres` service in `compose.yaml`. Alembic applies schema revisions, while the CLI supports administrator account setup and recovery.
