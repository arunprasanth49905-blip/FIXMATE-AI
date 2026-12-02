# FIXMATE AI

**AI-Based Software Bug Detection and Autonomous Code Repair — Phase 1, 2 & 3**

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

## Testing Instructions
```powershell
$env:PYTHONPATH="backend"; backend\.venv\Scripts\python.exe -m pytest backend\tests -v
cd frontend; npm.cmd test; .\node_modules\.bin\tsc.cmd -b; npm.cmd run build
```

## Known Limitations
- TypeScript analysis uses deterministic syntax/pattern checks without invoking `tsc` on untrusted user code; full cross-file type checking is deferred.
- Autonomous patch/repair application (`Code Repairs`), `Analytics`, and `History` views remain Phase 4+ features (**Coming Soon**).
- Residual TOCTOU window exists on Windows due to lack of kernel `O_NOFOLLOW`, mitigated via immediate pre-open revalidation and `fstat` checks.
