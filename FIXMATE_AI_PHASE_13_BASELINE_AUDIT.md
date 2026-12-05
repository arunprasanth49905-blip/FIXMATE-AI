# FIXMATE AI — Phase 13.0 Baseline Audit (Read-Only)

## 1. Git Baseline
- **Repository:** `https://github.com/arunprasanth49905-blip/FIXMATE-AI.git`
- **Branch:** `main`
- **HEAD:** `f1d6de323c7fbac060d61f06568da5a0d7e2b46b` (matches expected Phase 12 commit `f1d6de3`)
- **Remote (`origin/main`):** `f1d6de323c7fbac060d61f06568da5a0d7e2b46b` (synchronized)
- **Working Tree:** Clean (`## main...origin/main`, `0` staged, `0` modified, `0` untracked)

## 2. Installed Framework Versions (`backend/.venv`)
- `pydantic`: `2.11.3`
- `fastapi`: `0.115.12`
- `sqlalchemy`: `2.0.58`
- `django` / `flask`: not installed in `backend/.venv` (not required for AST-based static analysis; analyzed user code is never imported or executed).

## 3. Existing Rule Inventory
- **Python (`python_analysis_service.py`):** `PY001`, `PY002`, `PY002B`, `PY003`, `PY003B`, `PY003C`, `PY004`, `PY005`, `PY005B`, `PY006`, `PY007`, `PY008`, `PY009`, `PY010`, `PY011`, `PY012`, `PY013`, `PY014`, `PY015`, `PY016` (`20` rule IDs).
- **JavaScript (`javascript_analysis_service.py`):** `JS001`–`JS012` (`12` rule IDs).
- **TypeScript (`javascript_analysis_service.py` + `typescript_analysis_service.py`):** `TS001`–`TS012`, `TS101`–`TS104` (`16` rule IDs).
- **Cross-File (`project_graph_service.py`):** `GRAPH001`–`GRAPH004`, `SEM001` (`5` rule IDs + cross-file `PY013`).
- **Framework (`framework_analysis_service.py`):** `REACT001`–`REACT005`, `FASTAPI001`–`FASTAPI005`, `SQLA001`–`SQLA005` (`15` rule IDs).
- **AI Fallback (`gemini_analysis_service.py`):** `AI001` (`1` rule ID).
- **Django / Flask / Pydantic Rules:** `0` prior to Phase 13.

## 4. Baseline Test & Build Results
- **Backend (`python -m pytest backend/tests -q`):** `131 passed, 2 skipped, 2 warnings in 81.58s` (`2` skipped are pre-existing Windows symlink privilege tests in `test_path_security.py`).
- **Frontend (`npm.cmd test -- --run`):** `Test Files 1 passed (1)`, `Tests 13 passed (13)` (`Duration 19.34s`).
- **TypeScript & Vite Build (`npx.cmd tsc -b && npm.cmd run build`):** `✓ 2914 modules transformed`, `✓ built in 49.08s`.
