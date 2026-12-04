# Folio Pulse API

FastAPI and SQLAlchemy backend foundation for the investment tracker.

## Local setup

Use Python 3.10 or newer. From this directory, create and activate a virtual environment, then install requirements:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

For PostgreSQL, copy `.env.example` to `.env` and start the database:

```powershell
docker compose up -d db
```

The database defaults to a local SQLite file if `DATABASE_URL` is not set. Apply the schema migration from this directory, then start the API:

```powershell
alembic upgrade head
uvicorn app.main:app --reload
```

Migration `0002_users_and_ownership` requires `APP_USERNAME` and `APP_PASSWORD` to be set to the current legacy login (normally `folio_admin` and its existing password). It hashes that password and assigns existing asset classes and accounts to that user. The password is not written to the database in plaintext. The migrated account's email remains empty until profile setup; new registrations will require an email.

For deployment, schedule a brief maintenance window: back up the database, stop the current API, apply the migration with the same credentials configured on Render, deploy the updated backend, and then restart it. The old and new backend code are not compatible with the schema on opposite sides of this migration.

The health endpoint is available at `http://localhost:8000/api/v1/health`; interactive API docs are at `http://localhost:8000/docs`.

The initial API routes cover asset classes, accounts, transactions, valuations, account history, and account metrics. Records are archived rather than deleted so portfolio history is preserved. Duplicate valuation dates for one account return `409 Conflict`.

Permanent delete endpoints are available for asset classes, accounts, transactions, and valuations. Deleting an account also deletes its transactions and valuations; deleting an asset class deletes its accounts and all their entries. These actions cannot be undone.

## Render and Neon deployment

This repository includes `render.yaml` for a free Render web service. Create the service from this repository's Blueprint and provide these secrets/settings when prompted:

- `DATABASE_URL`: Neon connection string. Use the pooled connection string and the `postgresql+psycopg://` scheme (the app also converts Neon `postgresql://` and `postgres://` URLs automatically).
- `APP_USERNAME` and `APP_PASSWORD`: a strong, unique username and password for the single-owner sign-in screen.
- `CORS_ORIGINS`: the exact frontend origin, such as `https://folio-pulse-frontend.onrender.com` (no trailing slash). Comma-separate additional trusted origins if needed.
- `APP_ENV` is set to `production` by the Blueprint. Production startup fails closed if credentials are missing or if the database URL resolves to SQLite.

The API root directory is this repository root. Render installs dependencies with `pip install -r requirements.txt`, starts the service with Uvicorn on Render's `$PORT`, and checks `/api/v1/health`. Health reports success only when the database answers a simple query.

### Apply migrations on the free plan

Render's pre-deploy migration command is available only on paid web services. For the free plan, run migrations from this directory against Neon before deploying a schema change. In PowerShell, set `DATABASE_URL` to the Neon URL, then run:

```powershell
$env:DATABASE_URL = "postgresql+psycopg://USER:PASSWORD@HOST/DBNAME?sslmode=require"
& ..\.venv\Scripts\python.exe -m alembic upgrade head
Remove-Item Env:DATABASE_URL
```

The command above assumes the virtual environment is in the workspace parent directory. If it is inside this backend repository, use `& .\.venv\Scripts\python.exe -m alembic upgrade head` instead.

Do not commit a real database URL or owner password. Before running migration `0002` against Neon, make sure the current `APP_USERNAME` and `APP_PASSWORD` values are available in the migration process; use the same values configured on the existing Render service. For schema migrations, use Neon's direct connection string (pooling toggle off, so the hostname does not contain `-pooler`). The local SQLite default remains available only for development.

The API uses a single-owner HTTP Basic access gate when `APP_USERNAME` and `APP_PASSWORD` are configured. The frontend keeps credentials in the current browser tab's session storage and sends them over HTTPS to the API. Local development stays open when both variables are unset and `APP_ENV` is not production.

### API overview

- `GET|POST /api/v1/asset-classes`
- `PATCH /api/v1/asset-classes/{id}` and `POST /api/v1/asset-classes/{id}/archive`
- `DELETE /api/v1/asset-classes/{id}` (also permanently deletes its accounts and their records)
- `GET|POST /api/v1/accounts`
- `PATCH /api/v1/accounts/{id}` and `POST /api/v1/accounts/{id}/archive`
- `DELETE /api/v1/accounts/{id}` (also permanently deletes its transactions and valuations)
- `GET|POST /api/v1/accounts/{id}/transactions`; `PATCH /api/v1/transactions/{id}`
- `DELETE /api/v1/transactions/{id}`
- `GET|POST /api/v1/accounts/{id}/valuations`; `PATCH /api/v1/valuations/{id}`
- `DELETE /api/v1/valuations/{id}`
- `GET /api/v1/accounts/{id}/metrics`, `GET /api/v1/accounts/{id}/snapshots`, and `GET /api/v1/accounts/{id}/history`

OpenAPI documentation at `/docs` provides request and response schemas for these routes.
