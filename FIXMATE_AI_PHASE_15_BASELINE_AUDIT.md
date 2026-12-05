# FIXMATE AI — Phase 15.0 Baseline Audit (Read-Only)

**Project:** `D:\FIXMATE-AI`
**Branch:** `main`
**HEAD:** `ee81aeeb01dda82c83ab6291cb0c2a248419ba12` (`origin/main` synchronized)
**Working Tree:** Clean (no modified, staged, or untracked files)

---

## 1. Environment & Dependency Versions
- **Python:** `3.13.7`
- **Node.js:** `v24.19.0`
- **npm:** `11.17.0`
- **Backend dependencies (`backend/requirements.txt`):** `fastapi==0.115.12`, `uvicorn[standard]==0.34.0`, `pydantic==2.11.3`, `pydantic-settings==2.9.1`, `python-dotenv==1.1.0`, `google-genai==1.14.0`, `httpx==0.28.1`, `sqlalchemy==2.0.58`, `alembic==1.20.1`, `pytest==8.3.5`, `pytest-asyncio==0.26.0`.
- **Frontend dependencies (`frontend/package.json`):** `react@^19.1.0`, `react-dom@^19.1.0`, `@monaco-editor/react@^4.7.0`, `monaco-editor@^0.58.0`, `lucide-react@^0.511.0`, `typescript~5.8.3`, `vite@^6.3.5`, `vitest@^3.1.3`.

---

## 2. Existing Analysis Infrastructure & Rule Registry
- **Shared finding model (`backend/app/services/analysis_types.py`):** `DetectedFinding` dataclass + deterministic SHA-256 `compute_finding_fingerprint`.
- **Python static analysis (`python_analysis_service.py`):** `PY001`–`PY012`, `PY014`–`PY016` (`15` rules; `PY013` in `project_graph_service.py`).
- **JS/TS lexical & pattern analysis (`javascript_analysis_service.py`):** `JS002`–`JS012`, `TS002`–`TS012`, `scan_js_tokens` (`masked_code` + comments + syntax error).
- **TypeScript compiler/AST checks (`typescript_analysis_service.py`):** `TS101`–`TS104`.
- **Framework analysis (`framework_analysis_service.py`):** `REACT001`–`REACT005`, `FASTAPI001`–`FASTAPI005`, `FLASK001`–`FLASK005`, `DJANGO001`–`DJANGO005`, `SQLA001`–`SQLA005`, `PYDANTIC001`–`PYDANTIC005` (`25` rules).
- **Cross-file graph & semantic analysis (`project_graph_service.py`):** `GRAPH001`–`GRAPH004`, `PY013`, `SEM001`, `DJANGO005` (`ModuleIndex` via `SymbolIndexService`, `target_file_ids` filtering, `precomputed_indices` cache).
- **Full-stack integration (`fullstack_integration_service.py`):** `API001`–`API015`, `AUTH001`–`AUTH005`, `FPC001`–`FPC005`, `FSQL001`–`FSQL005`, `DREACT001`–`DREACT005` (`35` rules).
- **Orchestration & deduplication (`code_analysis_service.py`):** Per-file `512 KiB` and `4 MiB` aggregate analysis limits; line/rule/title deduplication (`_deduplicate_findings`).
- **Repair lifecycle (`repair_service.py`, `gemini_repair_service.py`):** Detection → Root-cause → Repair generation → Preview → Explicit approval → Apply (SHA-256 + backup) → Verify → Rollback.

---

## 3. Baseline Test & Build Results
- **Full backend suite (`python -m pytest -q`, `task-2354`):** `150 passed, 1 failed, 2 skipped, 2 warnings in 176.80s`
  - Failing test: `tests/test_phase13_benchmarks.py::test_phase13_benchmarks_performance_and_repair_compat` (`assert 15283.63 < 15000` at 1,000 files).
  - Isolated re-run (`python -m pytest tests/test_phase13_benchmarks.py -q`, `task-2374`): `1 failed` (`assert 15151.9 < 15000`, `67.19s`).
  - Note: All Phase 1–12 and Phase 14 unit/integration/benchmark tests passed at baseline; the `15000 ms` threshold on the 1,000-file Phase 13 performance test is slightly exceeded (`~15.15s`) under `tracemalloc` with Phase 14 enabled.
- **Frontend suite (`npm.cmd test -- --run`, `task-2355`):** `13 passed (13)` in `16.09s`.
- **Frontend typecheck & production build (`npx.cmd tsc -b && npm.cmd run build`, `task-2355`):** `✓ 2914 modules transformed`, `✓ built in 35.67s`, exit code `0`.

---

## 4. Baseline Limitations & Phase 15 Design Constraints
- Phase 15 rules must use new unique IDs (`PY017`–`PY024`, `JS-W019`–`JS-W026`, `TS-W019`–`TS-W026`, plus conservative async/concurrency, resource/lifecycle, framework-runtime, and cross-file runtime rules) with zero collisions.
- `runtime_analysis_service.py` must reuse `ModuleIndex.parsed_tree` and avoid duplicate AST/index construction or heavy allocations so 1,000-file scaling stays fast.
- Analyzed user code must never be executed, evaluated, imported, or loaded dynamically.
