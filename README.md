# THE PANTHEON — Backend (COMPANY_OS_PY_BE)

FastAPI backend and LangGraph deliberation workflow for the divine council MVP.
Four independent executive assessments (CEO, CFO, CTO, CSO), a challenge round, a
consolidated board-chair recommendation, and Founder-controlled decree recording.

## Included
- FastAPI application (`app/main:app`)
- SQLAlchemy models + startup seeding (SQLite by default; PostgreSQL optional)
- LangGraph board deliberation graph (assess → challenge → synthesize)
- LM Studio local inference plus configurable OpenAI-compatible cloud inference
- REST API under `/api` (health, executives, board meetings)

## Requirements
- Python 3.11+
- LM Studio, or an OpenAI-compatible cloud API
- PostgreSQL 15+ (optional; SQLite is the default quick-start database)

## Quick start

```bash
# Create and activate a virtual environment
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Create the environment file from the example
cp .env.example .env
# Edit .env if you want to route any role to a cloud provider (set CLOUD_API_KEY).
# Set CLERK_ISSUER to the HTTPS issuer for the Clerk instance used by the frontend.

# Start the API from the repository root
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

API docs: http://127.0.0.1:8000/docs

## Environment variables
Copy `.env.example` to `.env` and adjust as needed. All settings are read from
`.env` at the repository root (see `app/config.py`).

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | SQLAlchemy connection string (default: `sqlite:///./company_os.db`) |
| `API_CORS_ORIGINS` | `*` to allow all browser origins, or a comma-separated frontend-origin allowlist |
| `CLERK_ISSUER` | HTTPS issuer URL for the Clerk instance; required for authenticated API routes |
| `LOCAL_BASE_URL` / `LOCAL_API_KEY` / `LOCAL_MODEL` | LM Studio endpoint |
| `CLOUD_BASE_URL` / `CLOUD_API_KEY` / `CLOUD_MODEL` | OpenAI-compatible cloud endpoint |
| `*_PROVIDER` | `local` or `cloud` per role (CEO, CFO, CTO, CSO, BOARD) |
| `*_MODEL` | Optional per-role model override |
| `AGENT_CONCURRENCY` | Parallel agent call limit (default: `1`) |

## PostgreSQL (optional)

The included `docker-compose.yml` runs a PostgreSQL 16 database:

```bash
docker compose up -d db
```

Then set `DATABASE_URL=postgresql+psycopg://companyos:change-me-before-use@localhost:5433/companyos` in `.env`.

## API endpoints
- `GET /api/health`
- `GET /api/executives` (authenticated)
- `GET /api/meetings` (authenticated)
- `POST /api/meetings` (authenticated)
- `GET /api/meetings/{id}` (authenticated)
- `POST /api/meetings/{id}/run` (authenticated; returns `202 Accepted` while deliberation continues in the background)
- `GET /api/meetings/{id}/progress?after_id=0` (authenticated; meeting status and newly persisted run events)
- `POST /api/meetings/{id}/decision` (authenticated)

The frontend sends the Clerk session JWT as a bearer token. Set `CLERK_ISSUER` to
the exact HTTPS issuer shown in the Clerk instance's JWT. `API_CORS_ORIGINS=*`
allows all browser origins and Clerk `azp` values; otherwise configure the exact
frontend origins (including scheme and port).
The API verifies the token's
signature using the Clerk instance's JWKS, validates issuer and expiry, and checks
that its `azp` claim matches an origin in `API_CORS_ORIGINS` when an allowlist is
configured. With `*`, the API still requires a valid Clerk bearer token, but any
browser origin may call it. `/api/health` remains public for deployment health checks.

Each board run stores phase and agent start/completion/failure events in
`meeting_run_events`. The progress endpoint returns up to 100 events after the
provided event ID, allowing clients to poll without reloading the full run log.
Failed meetings can be retried; each attempt remains available in the event history.

Decision actions: `approve`, `reject`, `revise`, `defer`.

## Governance
This is a decision-support prototype, not a legally constituted council. Agents have no
email, payment, shell, Git write, deployment or clinical-device permissions. Founder
decrees are explicit; silence is never approval.