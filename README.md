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
| `API_CORS_ORIGINS` | Comma-separated CORS origins (default: `http://localhost:5173`) |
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
- `GET /api/executives`
- `GET /api/meetings`
- `POST /api/meetings`
- `GET /api/meetings/{id}`
- `POST /api/meetings/{id}/run`
- `POST /api/meetings/{id}/decision`

Decision actions: `approve`, `reject`, `revise`, `defer`.

## Governance
This is a decision-support prototype, not a legally constituted council. Agents have no
email, payment, shell, Git write, deployment or clinical-device permissions. Founder
decrees are explicit; silence is never approval.