# Backend

FastAPI backend with PostgreSQL Row-Level Security (RLS) for multi-tenant data isolation.

## Tech Stack

- **Framework**: FastAPI 0.115+
- **Database**: PostgreSQL 15+ with RLS
- **ORM**: SQLModel (SQLAlchemy + Pydantic)
- **Migrations**: Alembic
- **Package Manager**: uv
- **Testing**: pytest + testcontainers

## Quick Start

### With Docker (Recommended)

From the project root:

```bash
# Copy environment template (works out of the box)
cp .env.example .env

# Start all services with hot reload
docker compose watch

# View logs
docker compose logs -f backend

# Shell into container
docker compose exec backend bash
```

The default `.env.example` is pre-configured for local development. No changes needed.

### Local Development (without Docker)

If you prefer running outside Docker, you need a PostgreSQL database running separately:

```bash
# Install dependencies
uv sync
source .venv/bin/activate  # Linux/Mac
# .venv\Scripts\activate   # Windows

# Set environment variables (or use .env file)
export POSTGRES_SERVER=localhost
export POSTGRES_USER=postgres
export POSTGRES_PASSWORD=yourpassword
export POSTGRES_DB=edgeos
export SECRET_KEY=dev-secret-key
export SUPERADMIN=admin@example.com

# Run development server
fastapi dev app/main.py

# Server runs at http://localhost:8000
```

## Project Structure

```
backend/
├── app/
│   ├── api/                    # API modules
│   │   ├── router.py           # Main router aggregation
│   │   ├── shared/             # Shared utilities
│   │   │   ├── crud.py         # BaseCRUD generic class
│   │   │   ├── dependencies.py # FastAPI dependencies
│   │   │   ├── enums.py        # UserRole, CredentialType, etc.
│   │   │   └── response.py     # ListModel, Paging types
│   │   └── {resource}/         # Resource modules
│   │       ├── router.py       # FastAPI router
│   │       ├── crud.py         # Database operations
│   │       ├── models.py       # SQLModel table definitions
│   │       └── schemas.py      # Pydantic schemas
│   ├── core/
│   │   ├── config.py           # Settings from environment
│   │   ├── db.py               # Database engine
│   │   ├── security.py         # JWT handling
│   │   ├── tenant_db.py        # Tenant connection manager + RLS
│   │   └── dependencies/       # Core dependencies
│   │       └── users.py        # SessionDep, TenantSession, CurrentUser
│   ├── services/
│   │   ├── email/              # Email service
│   │   ├── storage.py          # S3 file storage
│   │   └── approval/           # Approval logic
│   ├── alembic/                # Database migrations
│   │   └── versions/           # Migration files
│   ├── templates/emails/       # Jinja2 email templates
│   ├── utils/                  # Utility functions
│   └── models.py               # Model re-exports for Alembic
├── tests/                      # Test suite
└── scripts/                    # Development scripts
```

## API Modules

Each resource follows this pattern:

| File | Purpose |
|------|---------|
| `models.py` | SQLModel table definitions with relationships |
| `schemas.py` | Pydantic schemas (Base, Create, Update, Public) |
| `crud.py` | Database operations extending BaseCRUD |
| `router.py` | FastAPI endpoints |

### Available Resources

| Resource | Endpoint | Description |
|----------|----------|-------------|
| Auth | `/v1/auth` | Authentication (login, verify, logout) |
| Tenants | `/v1/tenants` | Tenant management (superadmin only) |
| Users | `/v1/users` | Backoffice user management |
| Humans | `/v1/humans` | End-user/attendee accounts |
| Popups | `/v1/popups` | Event configuration |
| Applications | `/v1/applications` | Event applications |
| Attendees | `/v1/attendees` | Approved attendees |
| Products | `/v1/products` | Purchasable items/tickets |
| Payments | `/v1/payments` | Payment records |
| Groups | `/v1/groups` | Group registrations |
| Coupons | `/v1/coupons` | Discount codes |
| FormFields | `/v1/form-fields` | Custom form fields |
| Dashboard | `/v1/dashboard` | Analytics endpoints |

## Dependencies (DI)

### Database Sessions

| Dependency | Use Case | RLS |
|------------|----------|-----|
| `SessionDep` | Superadmin operations, tenant management | No |
| `TenantSession` | Tenant-scoped operations (ADMIN/VIEWER) | Yes |

### Authentication

| Dependency | Returns | Use Case |
|------------|---------|----------|
| `CurrentUser` | User object | Backoffice endpoints |
| `CurrentHuman` | Human object | Attendee-facing endpoints |
| `CurrentTenant` | Tenant object | Public endpoints (via X-Tenant-Id) |

### Example Usage

```python
from app.core.dependencies.users import TenantSession, CurrentUser
from app.api.shared.response import ListModel, Paging

@router.get("", response_model=ListModel[ProductPublic])
async def list_products(
    db: TenantSession,      # RLS-enabled session
    _: CurrentUser,         # Require authentication
    skip: int = 0,
    limit: int = 100,
) -> ListModel[ProductPublic]:
    results, total = product_crud.find(db, skip=skip, limit=limit)
    return ListModel(
        results=[ProductPublic.model_validate(r) for r in results],
        paging=Paging(skip=skip, limit=limit, total=total)
    )
```

## Database

### Migrations

```bash
# Inside backend container
docker compose exec backend bash

# Create migration after model changes
alembic revision --autogenerate -m "Add new field"

# Apply migrations
alembic upgrade head

# Rollback
alembic downgrade -1

# View migration history
alembic history
```

### Multi-Tenant RLS

Row-Level Security ensures tenant isolation:

1. All tenant-scoped tables have a `tenant_id` column
2. RLS policies filter rows: `tenant_id = (SELECT public.app_effective_tenant_id())`
3. `app_effective_tenant_id()` resolves the tenant from the database login
   (`session_user`). It uses the `app.tenant_id` setting only for logins that belong
   to no tenant. Policies must never read `app.tenant_id` directly: the client controls it

In the migration that creates a tenant-scoped table, call
`add_tenant_table_permissions("my_table")` (`app/alembic/utils.py`). It sets the grants,
RLS and policy; don't write the policy by hand.

```python
# Automatic tenant filtering
products = product_crud.find(tenant_session)  # Only returns tenant's products
```

## Testing

```bash
# Run all tests with coverage
bash scripts/test.sh

# Run specific test file
pytest tests/test_rls.py -v

# Run specific test
pytest tests/test_rls.py -k "test_tenant_isolation"

# Stop on first failure
pytest tests/ -x

# Whole suite in parallel, one worker per CPU (what CI runs)
uv run pytest -n auto
```

Tests use testcontainers for isolated PostgreSQL instances; under `-n` each
worker starts its own. SimpleFI and SMTP are replaced by in-memory fakes
(`simplefi` and `sent_emails` fixtures in `tests/conftest.py`), so tests never
reach the network.

## Code Quality

```bash
# Type checking + linting
bash scripts/lint.sh

# Auto-fix and format
bash scripts/format.sh

# Individual commands
uv run ruff check app     # Lint
uv run ruff format app    # Format
```

## Creating a New Resource

1. Create `api/{resource}/` directory
2. Add `models.py`:
   ```python
   from sqlmodel import SQLModel, Field
   from uuid import UUID

   class ResourceBase(SQLModel):
       name: str

   class Resources(ResourceBase, table=True):
       id: UUID | None = Field(default_factory=uuid4, primary_key=True)
       tenant_id: UUID = Field(foreign_key="tenants.id")
   ```
3. Add `schemas.py`:
   ```python
   class ResourceCreate(ResourceBase):
       pass

   class ResourceUpdate(SQLModel):
       name: str | None = None

   class ResourcePublic(ResourceBase):
       id: UUID
   ```
4. Add `crud.py`:
   ```python
   from app.api.shared.crud import BaseCRUD

   class ResourceCRUD(BaseCRUD[Resources, ResourceCreate, ResourceUpdate]):
       def __init__(self):
           super().__init__(Resources)

   resource_crud = ResourceCRUD()
   ```
5. Add `router.py` with endpoints
6. Register in `api/router.py`
7. Import model in `app/models.py`
8. Create migration: `alembic revision --autogenerate -m "Add resources"`

## Environment Variables

See the root `.env.example` for a complete list with defaults. Key variables:

### Required

| Variable | Default | Description |
|----------|---------|-------------|
| `POSTGRES_SERVER` | `db` | Database host (`db` for Docker) |
| `POSTGRES_PORT` | `5432` | Database port |
| `POSTGRES_USER` | `postgres` | Database user |
| `POSTGRES_PASSWORD` | - | Database password |
| `POSTGRES_DB` | `edgeos` | Database name |
| `SECRET_KEY` | - | JWT signing key (generate with `openssl rand -hex 32`) |
| `SUPERADMIN` | `admin@example.com` | Initial superadmin email |

### Optional

| Variable | Default | Description |
|----------|---------|-------------|
| `POSTGRES_SSL_MODE` | `prefer` | SSL mode (`prefer`, `require`, `disable`) |
| `SMTP_HOST` | - | SMTP server (empty = emails disabled) |
| `SMTP_PORT` | `587` | SMTP port |
| `SMTP_USER` | - | SMTP username |
| `SMTP_PASSWORD` | - | SMTP password |
| `SENDER_EMAIL` | `noreply@example.com` | From address for emails |
| `STORAGE_ENDPOINT_URL` | `http://localhost:9000` | S3-compatible endpoint |
| `STORAGE_ACCESS_KEY` | `minioadmin` | S3 access key |
| `STORAGE_SECRET_KEY` | `minioadmin` | S3 secret key |
| `STORAGE_BUCKET` | `edgeos` | S3 bucket name |
| `REDIS_URL` | `redis://redis:6379` | Redis connection URL |
| `OUTBOUND_WEBHOOKS_ALLOW_PRIVATE` | `false` | In the `dev` environment only, allow HTTP and non-public webhook destinations |
| `SENTRY_DSN` | - | Sentry DSN for error tracking |
| `THIRD_PARTY_ACCESS_TOKEN_EXPIRE_MINUTES` | `15` | SSO and third-party OTP JWT lifetime (1–60 minutes); old `SSO_ACCESS_TOKEN_EXPIRE_MINUTES` env name accepted as fallback |
| `THIRD_PARTY_REFRESH_TOKEN_IDLE_DAYS` | `8` | Refresh inactivity window (1–30 days), capped at absolute grant expiry |
| `THIRD_PARTY_GRANT_EXPIRE_DAYS` | `30` | Absolute third-party authorization lifetime (1–90 days), never extended by refresh |

For local development with Docker, all defaults work out of the box. For production, see the main README.

### Outbound webhooks

Tenant admins can configure an HTTPS destination for `payment.approved` and
limit it to a gathering or receive events for all gatherings. Slack incoming
webhook URLs work directly: Slack renders the payload's `text` field. Create
the webhook disabled, send a **TEST** delivery from the backoffice, then enable
it. Keep the URL private; the backoffice displays only the destination origin.

Live events follow the first committed approval, including manual approvals.
Free orders, admin grants, and application fees are excluded. Each event
contains the full order amount in its original currency, purchased items,
ticket count, and sale time, with no buyer information.

For custom receivers, verify `X-EdgeOS-Signature` (`t=<unix>,v1=<hex>`) using
HMAC-SHA256 and the exact bytes `t + "." + raw_body`. The signing secret is
shown only when created or rotated. EdgeOS retries HTTP 429, 5xx, and connection
failures, but not ambiguous read or write failures. Delivery is best-effort and
does not require Redis.

Each live event is sent once per webhook: only the request that commits the
payment's single `pending` → `approved` transition (serialized by a row lock)
schedules it, so provider replays and repeated approvals do not send again.
Receivers should still deduplicate by the `X-EdgeOS-Delivery` UUID, which is
derived from the webhook and the payment and stays stable across retries.

### Third-party refresh tokens

SSO exchange and third-party OTP authentication issue a short-lived JWT plus a
rotating refresh token. Normal portal/backoffice JWT lifetimes are unchanged.
See the [partner integration contract](../examples/third-party-sso/INTEGRATION.md)
for response fields, refresh/revoke routes, portal disconnect controls and
client rollout requirements.

Apply migration `a1d3f5b7c9e2` before deploying. Grant and refresh storage is
backend-private, with forced tenant RLS and no tenant application/viewer role
privileges. Only hashes of refresh credentials are persisted. Authentication of
new grant-bound JWTs performs online checks (no revocation cache), so the
database must be available; failures do not fall back to trusting JWTs alone.
Existing JWTs without a grant ID retain their previous expiry behavior and
cannot be converted into refresh credentials.

Run the retention job daily in the intended environment:

```bash
cd backend
uv run python scripts/purge_third_party_grants.py
```

It deletes grants more than one day past their **absolute** expiry in bounded
batches and cascades their refresh history. Consumed ancestors of a live grant
must remain available for replay detection. Revoking a grant does not revoke
separate personal/agent API keys; those keep their own lifecycle.

## Public tenant database endpoint

Set `TENANT_DB_PUBLIC_HOST` (for example, `db.edgeos.world`) only after the
tenant PostgreSQL listener on port 5432 has been verified. This setting
controls the host shown in tenant credentials and adds `sslmode=verify-full`
to copied backoffice URLs. Client drivers must trust the database server's CA.
The setting does not enable TLS on PostgreSQL, publish a port, or change the
backend's internal `POSTGRES_SERVER`, `POSTGRES_PORT`, or `POSTGRES_SSL_MODE`.
Leave it unset to preserve the existing credentials response and copied URL.

## Scheduled jobs

Some features rely on a background job that runs on a recurring schedule.
Jobs are exposed as plain Python module entrypoints (no HTTP endpoint, no
auth surface) so any scheduler that can run a container or invoke a Python
process on an interval is enough — the scheduler configuration lives in your
deployment, not in this repository.

### Available jobs

| Job | Module | Recommended interval | Description |
|-----|--------|----------------------|-------------|
| Check-in pass dispatch | `app.jobs.checkin_pass_dispatch` | Hourly | Sends the check-in pass email (with QR codes) to buyers whose popup is within the send window (`start_date - checkin_pass_lead_days <= now < end_date`). Idempotent. |

### Invoking a job

```bash
uv run python -m app.jobs.checkin_pass_dispatch
```

Exit code is `0` when the dispatch completes (possibly a no-op when nothing is
due) and `1` when at least one buyer failed. A Postgres advisory lock protects
against overlapping runs, so occasional schedule overlap is safe.

### Scheduling examples

These are reference snippets only — no infrastructure code ships in this repo.

Plain crontab:

```cron
0 * * * * docker run --rm --env-file /etc/edgeos.env edgeos-backend \
  uv run python -m app.jobs.checkin_pass_dispatch
```

Kubernetes CronJob:

```yaml
apiVersion: batch/v1
kind: CronJob
metadata:
  name: checkin-pass-dispatch
spec:
  schedule: "0 * * * *"
  jobTemplate:
    spec:
      template:
        spec:
          restartPolicy: OnFailure
          containers:
            - name: dispatch
              image: ghcr.io/your-org/edgeos-backend:latest
              command: ["uv", "run", "python", "-m", "app.jobs.checkin_pass_dispatch"]
              envFrom:
                - secretRef:
                    name: edgeos-env
```

AWS EventBridge Scheduler → ECS RunTask: target an ECS task definition that
shares the backend image and uses the command override
`["uv","run","python","-m","app.jobs.checkin_pass_dispatch"]`.

### Adding a new job

1. Create `app/jobs/<your_job>.py` with a `main() -> int` function and an
   `if __name__ == "__main__": sys.exit(main())` block.
2. Keep the heavy logic in `app/services/`. The job module should only
   orchestrate: open a session, call the service, log the result, return an
   exit code.
3. Add a row to the table above.

## API Documentation

When running, documentation is available at:

- **Swagger UI**: http://localhost:8000/docs
- **ReDoc**: http://localhost:8000/redoc
- **OpenAPI JSON**: http://localhost:8000/api/v1/openapi.json
