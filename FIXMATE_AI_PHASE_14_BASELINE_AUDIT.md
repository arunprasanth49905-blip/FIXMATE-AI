# FIXMATE AI — Phase 14.0 Baseline Audit (Read-Only)

## 1. Git & Environment Baseline
- **Branch:** `main`
- **HEAD:** `e07bb3c254dc4a1c9dd31b5bf967ad504ccd5109` (`origin/main` at `e07bb3c254dc4a1c9dd31b5bf967ad504ccd5109`)
- **Working Tree:** Clean (`## main...origin/main`, `0` staged, `0` modified, `0` untracked)
- **Python:** `3.13.7` (`backend\.venv\Scripts\python.exe`)
- **Node.js / npm:** `v24.19.0` / `11.17.0`

## 2. Baseline Test & Build Results
- **Backend (`python -m pytest backend/tests -q`):** `140 passed, 2 skipped, 2 warnings in 105.82s` (`2` skipped are pre-existing Windows symlink privilege tests in `test_path_security.py`).
- **Frontend Vitest (`npm.cmd test -- --run`):** `Test Files 1 passed (1)`, `Tests 13 passed (13)` (`Duration 15.57s`).
- **TypeScript & Vite Build (`npx.cmd tsc -b && npm.cmd run build`):** `✓ 2914 modules transformed`, `✓ built in 35.49s`.

## 3. Architecture & Rule Inventory
- **Single-File Dispatch (`StaticAnalysisService`):**
  - `PythonAnalysisService`: `PY001`–`PY016` (`20` rule IDs).
  - `JavaScriptAnalysisService`: `JS001`–`JS012` (`12` rule IDs).
  - `TypeScriptAnalysisService`: `TS001`–`TS012`, `TS101`–`TS104` (`16` rule IDs).
  - `FrameworkAnalysisService`: `REACT001`–`REACT005`, `FASTAPI001`–`FASTAPI005`, `SQLA001`–`SQLA005`, `DJANGO001`–`DJANGO005`, `FLASK001`–`FLASK005`, `PYDANTIC001`–`PYDANTIC005` (`30` rule IDs).
- **Cross-File & Graph (`SymbolIndexService` + `ProjectGraphService`):**
  - `GRAPH001`–`GRAPH004`, `SEM001`, cross-file `PY013`, cross-file `SQLA001`, cross-file `DJANGO005`.
- **AI Fallback (`GeminiAnalysisService`):** `AI001`.
- **Phase 14 Gap:** Prior to Phase 14, FIXMATE AI had no cross-stack contract analysis between frontend (`fetch`/axios/TypeScript interfaces/auth) and backend (FastAPI/Flask/Django routes, Pydantic models, SQLAlchemy/Flask lifecycles).
- **Preserved Safeguards:** `512 KiB` per-file limit, `4 MiB` aggregate limit, path-security/symlink checks, auth/ownership isolation, and Phase 4 repair lifecycle (`generate -> preview -> approve -> apply -> verify -> rollback`).
