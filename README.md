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

This repository includes `render.yaml` for the Render API service. Configure these values on the **backend web service**:

- `DATABASE_URL`: Neon PostgreSQL connection string. Use the pooled URL for runtime and the `postgresql+psycopg://` scheme.
- `CORS_ORIGINS`: exact frontend origin, such as `https://folio-pulse-frontend.onrender.com`, with no trailing slash.
- `APP_BASE_URL`: exact HTTPS frontend origin used to construct verification and password-reset links.
- `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`, and `SMTP_USE_SSL`: credentials and sender settings from your email provider. Port 587 normally uses `SMTP_USE_SSL=false` with STARTTLS; port 465 normally uses `SMTP_USE_SSL=true`.
- `APP_ENV` is set to `production` in the Blueprint. Production requires PostgreSQL.

Never commit Neon or SMTP credentials. The API runs Uvicorn on Render's `$PORT` and checks `/api/v1/health`.

### Migrations

The production database already has the user-ownership and auth-session migrations (`0002_users_and_ownership` and `0003_auth_session_security`) applied. Phase 5 adds no database migration; **do not rerun those migrations as part of this release**. For a future schema change, use the manual migration steps in [deployment-runbook.md](../deployment-runbook.md), because Render's free web service does not provide a pre-deploy command.

Migration `0002` alone needs the legacy `APP_USERNAME` and `APP_PASSWORD` values while it backfills the original account. Those values are no longer runtime authentication settings and should not be added to the deployed service. The deployed API now accepts authenticated cookie sessions only.

### Authentication and email

The API exposes registration, email verification, session login/logout, password recovery, and profile-management routes under `/api/v1/auth`. Passwords use Argon2id hashes. Random session tokens are stored as hashes and sent in `HttpOnly`, `Secure` production cookies. Production cookies use `SameSite=None` so the browser sends them between the separate Render frontend and API sites; local development uses `SameSite=Lax`. Authenticated writes still require a CSRF token and an allowed origin. Auth attempts are rate-limited in the database.

The React app sends cookies and CSRF tokens and no longer uses HTTP Basic or browser credential storage. Every investment-data operation is scoped to the session user's `user_id`; nested transactions and valuations are authorized through their owning account. Cross-user or missing records return the same `404` response.

Email delivery is unavailable until the SMTP values above are set and the sender is verified with the provider. Registration and profile email changes require verification. Password-reset responses remain generic whether or not an account matches the submitted email.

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
