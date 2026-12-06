# FIXMATE AI

**AI-Based Software Bug Detection and Autonomous Code Repair — Phases 1–18 (Final Development and Deployment Preparation)**

FIXMATE AI is a modular developer platform built with FastAPI, SQLAlchemy 2.0, Alembic, SQLite, Google Gemini (`google-genai` SDK), and a React 19 + TypeScript + Vite developer dashboard.

## Implemented Capabilities

### Phase 1 (Foundation)
- Modular FastAPI backend (`backend/`) with Pydantic Settings, secret-redacting logging, structured exception handling, and CORS restricted to `http://localhost:5173`
- Google Gemini integration (`backend/app/services/gemini_service.py`) with server-side `GEMINI_API_KEY` and on-demand connectivity testing
- Light-themed React 19 + TypeScript + Vite developer dashboard (`frontend/`)

### Phase 2 (Database Architecture & Domain Models)
- SQLAlchemy 2.0 + Alembic (`backend/app/db/`, `backend/alembic/`) targeting `backend/fixmate.db`
- Domain models: `SystemMetadata`, `Project`, `ProjectFile`, `CodeAnalysis`, `BugFinding`, `Repair`, `RepairHistory`
- Database-backed CRUD APIs and frontend `Projects` management view

### Phase 3 (Filesystem Security, File Discovery & Bug Detection)
- **Filesystem Security Gate (`backend/app/services/path_security.py`)**:
  - Workspace containment via `ALLOWED_WORKSPACE_ROOTS` (default: `<project_root>/workspaces`)
  - Canonicalization, `..` traversal rejection, UNC/extended-device/ADS/reserved-Windows-name rejection, symlink & Windows junction/reparse-point blocking, and TOCTOU-resistant `safe_open_read_bytes`
  - Protected exclusions: `.git`, `.venv`, `venv`, `node_modules`, `__pycache__`, `.env`, `.env.*`, private keys, credentials, databases, and logs
- **File Discovery & Indexing (`backend/app/services/file_discovery_service.py`)**:
  - Safe non-following recursive discovery for Python (`.py`), JavaScript (`.js`, `.jsx`), and TypeScript (`.ts`, `.tsx`)
  - Enforces `MAX_FILE_SIZE_BYTES` (default 512 KB), `MAX_SCAN_FILES` (default 2,000), binary/null-byte rejection, strict UTF-8 validation, and SHA-256 sync (`POST /api/v1/projects/{id}/scan-files`)
- **Static & Gemini-Assisted Bug Detection (`backend/app/services/*_analysis_service.py`)**:
  - Read-only Python (`ast`), JavaScript, and TypeScript static analysis that works independently of Gemini
  - Optional Gemini AI review (`POST /api/v1/projects/{id}/analyze`) with secret scrubbing, prompt/token budgets, and strict JSON validation
  - Frontend **Code Analysis** and **Bug Detection** views with severity/language/file filtering and search

## Workspace Configuration
Set `ALLOWED_WORKSPACE_ROOTS` in `backend/.env` as a JSON array or comma-separated list of absolute directory paths (never a filesystem root like `C:\` or `/`).

## Key API Endpoints (`/api/v1`)
- `GET /health`, `GET /system/info`, `GET /system/ai-status`, `POST /system/ai-test`, `GET /system/overview`
- `POST /projects`, `GET /projects`, `GET /projects/{id}`, `PATCH /projects/{id}`, `DELETE /projects/{id}`
- `POST /projects/{id}/files`, `GET /projects/{id}/files`, `POST /projects/{id}/scan-files`
- `POST /projects/{id}/analyze`, `GET /projects/{id}/findings`
- `GET /analyses`, `GET /analyses/{id}`, `GET /analyses/{id}/findings`

## Database Migrations (Alembic Authority)
Alembic (`backend/alembic/`) is the single schema migration authority for `fixmate.db`. Application startup does not silently create or alter production tables.

From `backend/`:
```powershell
# Check current revision and heads
.\.venv\Scripts\alembic.exe current
.\.venv\Scripts\alembic.exe heads

# Upgrade a fresh or existing local database to the latest revision
.\.venv\Scripts\alembic.exe upgrade head

# Start the backend after migrations
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8001
```

## Administrator Bootstrap & Secure Password Setup
- On startup, if no administrator exists and `ADMIN_PASSWORD` is configured, the backend bootstraps the single administrator account (`ADMIN_EMAIL`, default `admin@fixmate.local`).
- To set or reset the existing administrator password securely without storing plaintext secrets in `.env` or CLI arguments:
```powershell
cd backend
.\.venv\Scripts\python.exe -m app.cli.reset_admin_password
```

## Production Deployment (Render + Vercel)

### Backend on Render (`render.yaml` + Supabase Free)
1. Create a free Supabase project (PostgreSQL database + private Storage bucket `fixmate-workspaces`).
2. Connect this repository in the Render Dashboard (Blueprint or Web Service with Root Directory `backend`).
3. Render builds with `pip install -r requirements.txt` and starts with `uvicorn app.main:app --host 0.0.0.0 --port $PORT` (migrations are **not** run automatically on startup; run `alembic upgrade head` manually only after verifying Supabase connectivity, backup/recovery readiness, migration inventory, and explicit authorization).
4. Health check endpoint: `/api/v1/health`.
5. Set required environment variables in Render (`DATABASE_URL` for Supabase PostgreSQL, `STORAGE_BACKEND=supabase`, `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `JWT_SECRET_KEY`, `GEMINI_API_KEY`, `CORS_ORIGINS=["https://<your-vercel-app>.vercel.app"]`). See [DEPLOYMENT_ENVIRONMENT_VARIABLES.md](DEPLOYMENT_ENVIRONMENT_VARIABLES.md).
6. **Authentication & Same-Origin Proxy:** Current authentication supports email/password login (Google OAuth is not implemented). Vercel's `api/proxy.js` proxies `/api/v1/*` to `RENDER_API_URL` so `HttpOnly` access cookies and CSRF tokens stay first-party on the Vercel origin.
7. Note: This repository preparation does not deploy the application, create Supabase/Render/Vercel projects, or provision paid resources.

### Frontend on Vercel (`vercel.json`)
1. Import this repository in Vercel with Root Directory `.` (uses root `vercel.json`: `cd frontend && npm ci`, `cd frontend && npm run build`, output `frontend/dist`, `/api/v1/*` proxy rewrite to `api/proxy.js`, and SPA rewrite to `/index.html`).
2. Set `RENDER_API_URL=https://<your-render-service>.onrender.com` in Vercel Environment Variables (server-side proxy target). Leave `VITE_API_BASE_URL` unset so the frontend uses `/api/v1`.
3. Never place `GEMINI_API_KEY`, `JWT_SECRET_KEY`, `DATABASE_URL`, or `SUPABASE_SERVICE_ROLE_KEY` in `VITE_*` variables.

## Testing Instructions
```powershell
cd backend; .\.venv\Scripts\python.exe -m pytest -q
cd frontend; npm.cmd test -- --run; npx.cmd tsc -b; npm.cmd run build
```

## Known Limitations
- **Render Free-Tier Persistence:** Render's free web service filesystem is ephemeral; SQLite (`fixmate.db`), `workspaces/`, and `backups/` do not persist across restarts/redeploys and are not suitable for durable multi-user production data without a paid Persistent Disk or managed PostgreSQL migration.
- **No Docker Sandbox Execution:** All analysis is pure static/AST/lexical analysis; arbitrary user code execution is not performed and Docker-in-Docker is unsupported on standard Render web services.
- **Single-Tenant Architecture:** Multi-user JWT authentication and application-level rate limiting are not included in this baseline.
- **TypeScript Analysis Scope:** Uses deterministic syntax/semantic checks without invoking `tsc` on untrusted user code.
- **Frontend History View:** `History` remains a placeholder (`ComingSoonView`), while `Analytics`, `Settings`, `Code Repairs`, `Code Analysis`, `Bug Detection`, and `Projects` are implemented.
