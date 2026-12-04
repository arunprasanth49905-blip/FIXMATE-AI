# FIXMATE AI — Phase 12.0 Read-Only Baseline Audit

## 1. Git Baseline
- **Branch:** `main`
- **HEAD:** `c459d8289046005728503cd8a2b2b4c85fedca6f` (`c459d82 feat: improve advanced semantic bug detection`)
- **Remote (`origin/main`):** `c459d8289046005728503cd8a2b2b4c85fedca6f` (synchronized)
- **Working Tree:** Clean (`## main...origin/main`, `0` staged, `0` modified, `0` untracked)

## 2. Installed Dependencies Inventory (Read-Only)
- **Backend (`backend/requirements.txt`):** `fastapi==0.115.12`, `uvicorn[standard]==0.34.0`, `pydantic==2.11.3`, `pydantic-settings==2.9.1`, `python-dotenv==1.1.0`, `google-genai==1.14.0`, `httpx==0.28.1`, `sqlalchemy==2.0.58`, `alembic==1.20.1`, `pytest==8.3.5`, `pytest-asyncio==0.26.0`.
- **Frontend (`frontend/package.json`):** React `^19.1.0`, TypeScript `~5.8.3`, Vite `^6.3.5`, Vitest `^3.1.3`, `@monaco-editor/react` `^4.7.0`.

## 3. Existing Detection Architecture
- `StaticAnalysisService` (`backend/app/services/static_analysis_service.py`) dispatches per-file analysis to:
  - `PythonAnalysisService` (`PY001`–`PY016`) via Python `ast`.
  - `JavaScriptAnalysisService` (`JS001`–`JS012`) via lexical token masking (`scan_js_tokens`) and block-scoped regexes.
  - `TypeScriptAnalysisService` (`TS001`–`TS012`, `TS101`–`TS104`) via `scan_js_tokens` + `run_js_family_checks` + TS checks.
- `SymbolIndexService` + `ProjectGraphService` (`GRAPH001`–`GRAPH004`, `SEM001`, cross-file `PY013`) provide request-local `ModuleIndex` caching and depth-2 dependency traversal.
- **Framework Gap:** Prior to Phase 12, FIXMATE AI has **zero** React (`REACT*`), FastAPI (`FASTAPI*`), or SQLAlchemy (`SQLA*`) framework-specific rules.

## 4. Baseline Test & Build Results
- **Backend (`python -m pytest backend/tests -q`):** `127 passed, 2 skipped, 2 warnings in 45.48s` (`2` skipped are Windows symlink privilege tests in `test_path_security.py`).
- **Frontend (`npm.cmd test -- --run`):** `Test Files 1 passed (1)`, `Tests 13 passed (13)` (`Duration 15.86s`).
- **TypeScript & Vite Build (`npx.cmd tsc -b && npm.cmd run build`):** `✓ 2914 modules transformed`, `✓ built in 51.74s`.
- **Security & Repair Pipeline:** `512 KiB` per-file, `4 MiB` aggregate limits, path-security checks, and Phase 4 repair lifecycle (`generate -> preview -> approve -> apply -> verify -> rollback`) are intact and verified.
