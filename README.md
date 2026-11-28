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

The health endpoint is available at `http://localhost:8000/api/v1/health`; interactive API docs are at `http://localhost:8000/docs`.

The initial API routes cover asset classes, accounts, transactions, valuations, account history, and account metrics. Records are archived rather than deleted so portfolio history is preserved. Duplicate valuation dates for one account return `409 Conflict`.

### API overview

- `GET|POST /api/v1/asset-classes`
- `PATCH /api/v1/asset-classes/{id}` and `POST /api/v1/asset-classes/{id}/archive`
- `GET|POST /api/v1/accounts`
- `PATCH /api/v1/accounts/{id}` and `POST /api/v1/accounts/{id}/archive`
- `GET|POST /api/v1/accounts/{id}/transactions`; `PATCH /api/v1/transactions/{id}`
- `GET|POST /api/v1/accounts/{id}/valuations`; `PATCH /api/v1/valuations/{id}`
- `GET /api/v1/accounts/{id}/metrics`, `GET /api/v1/accounts/{id}/snapshots`, and `GET /api/v1/accounts/{id}/history`

OpenAPI documentation at `/docs` provides request and response schemas for these routes.
