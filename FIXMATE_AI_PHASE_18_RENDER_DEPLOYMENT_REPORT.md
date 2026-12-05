# FIXMATE AI — Phase 18.4: Render Backend Deployment Report

## 1. Render Configuration (`render.yaml`)
- **Service Type:** `web` (`runtime: python`, `plan: free`)
- **Root Directory:** `backend`
- **Build Command:** `pip install -r requirements.txt`
- **Start Command:** `uvicorn app.main:app --host 0.0.0.0 --port $PORT` (dynamically binds Render's `$PORT`)
- **Health Check:** `/api/v1/health` (`health.py` checks SQLAlchemy engine connectivity and returns `status: "healthy"` / `"degraded"`).
- **Secrets Hygiene:** `GEMINI_API_KEY` and `CORS_ORIGINS` use `sync: false` in `render.yaml` so secrets and production origins are configured only in the Render Dashboard.

## 2. Database & Persistent Storage Evaluation
The current backend (`backend/app/db/session.py`) targets SQLite (`sqlite:///./fixmate.db` with `PRAGMA foreign_keys=ON`) and stores managed project files and repair backups on the local filesystem (`workspaces/`, `backups/`).

| Option | Cost | Persistence | Backup & Recovery | SQLAlchemy / Migration Effort | Concurrent Access | Render Compatibility |
| --- | --- | --- | --- | --- | --- | --- |
| **A. Render Free Web Service (Ephemeral FS + SQLite)** | Free (`$0/mo`) | **Ephemeral** — data lost on restart/redeploy/spin-down | None across redeploys | Zero changes required | Single-process only | Works out-of-the-box for demos/smoke tests |
| **B. Render Persistent Disk + SQLite** | Paid (requires Starter/paid instance + disk) | Persistent across restarts/redeploys | Render disk snapshots | Zero SQLAlchemy changes; point `DATABASE_URL` & `ALLOWED_WORKSPACE_ROOTS` to mount path | Single-instance write lock (`check_same_thread=False`) | Supported on paid Render plans only |
| **C. Managed PostgreSQL + Object/Disk Workspace** | Free tier (expires/limited) or Paid | DB persistent; workspaces still ephemeral unless externalized | Managed PG backups | Requires updating `create_db_engine` (`session.py` currently assumes SQLite) + `psycopg` driver + Alembic PG verification | Multi-worker safe | Best long-term DB architecture, requires code migration |

**Decision & Blocker:** No paid service was enabled without user approval. `render.yaml` uses the free tier for deployment readiness while explicitly documenting that **SQLite and workspace files on Render's free tier are ephemeral**.

## 3. Docker Sandbox Compatibility
- **Baseline Finding:** FIXMATE AI does **not** invoke Docker or execute user code (`0` Docker/sandbox execution modules in `backend/app/`). All detection is pure-Python `ast` and JS/TS lexical/structural analysis.
- **Render Hosting Reality:** Standard Render web services do not expose a Docker daemon (Docker-in-Docker is unsupported). Because FIXMATE AI performs static analysis only, no Docker sandbox is required—and arbitrary code execution is **not** supported on Render.

## 4. Live Deployment Status
- **Status:** **PENDING USER AUTHORIZATION & RENDER LOGIN** — `render.yaml` is ready; live deployment to Render requires connecting the GitHub repository in the Render Dashboard and setting `GEMINI_API_KEY` + `CORS_ORIGINS`.
