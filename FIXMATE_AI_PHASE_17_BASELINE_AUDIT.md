# FIXMATE AI — Phase 17.0: Advanced Detection Intelligence Baseline Audit (READ-ONLY)

**Project:** `D:\FIXMATE-AI`
**Branch:** `main`
**HEAD:** `ad0ede236b26938e8f7ddacd2f2fe75a4d7f02e8` (`origin/main` synchronized)
**Working Tree:** Clean prior to this report; zero source, test, config, or DB edits performed
**Audit Verdict:** **PASS WITH LIMITATIONS** *(synthetic benchmarks only; minor cross-service rule overlap and JS/TS arrow-function gaps documented for Phase 17)*

---

## 1. Git & Environment Verification

- **Git:** `main` at `ad0ede236b26938e8f7ddacd2f2fe75a4d7f02e8`, `origin/main` at `ad0ede236b26938e8f7ddacd2f2fe75a4d7f02e8`.
- **Toolchain:** `Python 3.13.7`, `Node.js v24.19.0`, `npm 11.17.0`, `TypeScript 5.8.3`.
- **Dependencies:** `backend/requirements.txt` (`fastapi==0.115.12`, `pydantic==2.11.3`, `sqlalchemy==2.0.58`, `alembic==1.20.1`, `google-genai==1.14.0`, `pytest==8.3.5`); `frontend/package.json` (`react@^19.1.0`, `vite@^6.3.5`, `vitest@^3.1.3`).

---

## 2. Complete Detection-Rule Inventory (173 Rule Definitions, 172 Unique IDs)

| Service | Rules | Rule IDs | Scope |
|---|---:|---|---|
| `python_analysis_service.py` | 15 | `PY001`–`PY012`, `PY014`–`PY016` | Single-file & project-wide |
| `javascript_analysis_service.py` | 24 | `JS001`–`JS012`, `TS001`–`TS012` | Single-file & project-wide |
| `typescript_analysis_service.py` | 4 | `TS101`–`TS104` | Single-file & project-wide |
| `framework_analysis_service.py` | 30 | `REACT001`–`REACT005`, `FASTAPI001`–`005`, `DJANGO001`–`005`, `FLASK001`–`005`, `SQLA001`–`005`, `PYDANTIC001`–`005` | Single-file & project-wide |
| `project_graph_service.py` | 7 | `GRAPH001`–`GRAPH004`, `PY013`, `SEM001`, `DJANGO005` | Project-wide (`ProjectGraphService`) |
| `fullstack_integration_service.py` | 35 | `API001`–`API015`, `AUTH001`–`005`, `FPC001`–`005`, `FSQL001`–`005`, `DREACT001`–`005` | Project-wide (`ProjectGraphService`) |
| `runtime_analysis_service.py` | 43 | `PY017`–`024`, `JS-W019`–`026`, `TS-W019`–`026`, `ASYNC001`–`005`, `RES001`–`004`, `FWRT001`–`006`, `XRT001`–`004` | Single-file & project-wide (`ProjectGraphService`) |
| `interprocedural_analysis_service.py` | 14 | `DF001`–`006`, `JS-DF001`–`004`, `TS-DF001`–`004` | Single-file & project-wide (`ProjectGraphService`) |
| `gemini_analysis_service.py` | 1 | `AI001` | Optional Gemini-assisted pass |

- **Note on `DJANGO005`:** Defined in both `framework_analysis_service.py` (single-file Django signal/query checks) and `project_graph_service.py` (cross-file checks).

---

## 3. Detection Architecture Trace & Gaps

Pipeline: `CodeAnalysisService.analyze_project` (enforces `512 KiB` per-file & `4 MiB` aggregate limits) → `StaticAnalysisService` (`Python` AST / `JS`/`TS` lexical & React/TS checks) → `ProjectGraphService.analyze_dependencies` (single-pass `SymbolIndexService.build_module_index` cached in `precomputed_indices`) → `analyze_python_frameworks` → `analyze_fullstack_integration` → `analyze_runtime_behavior` → `analyze_interprocedural_dataflow` → `CodeAnalysisService._deduplicate_findings` → persisted `BugFindingRead`.

Observed architectural safeguards:
- Single `ModuleIndex` build per file (`0` duplicate index builds).
- `target_file_ids` respected across all project-graph/fullstack/runtime/interprocedural passes.
- Syntax errors handled gracefully (`parse_failed=True` skips AST passes cleanly).

---

## 4. Baseline Test & Benchmark Metrics (Measured)

- **Full Backend Suite (`python -m pytest -q`, `task-2817`):** **`172 passed, 2 skipped, 2 warnings in 211.94s`**.
- **Frontend Suite (`npm.cmd test -- --run`, `task-2818`):** **`15 passed (15)` in `17.69s`**.
- **Benchmarks (all synthetic datasets, reported separately):**
  - `Phase 5`: `TP=37, FP=0, TN=8, FN=0` (`P=1.0, R=1.0, F1=1.0`; Python `18/3`, JS `10/3`, TS `9/2`)
  - `Phase 8`: `185` cases, `TP=157, FP=0, TN=29, FN=0` (`P=1.0, R=1.0, F1=1.0`)
  - `Phase 9`: `28` cases (`3` excl), `TP=20, FP=0, TN=11, FN=0` (`1.0`)
  - `Phase 10`: `18` cases (`3` excl), rule `TP=21, FP=0, TN=6, FN=0`, case `TP=12, TN=6` (`1.0`)
  - `Phase 11`: `14` cases (`3` excl), rule `TP=16, FP=0, TN=5, FN=0`, case `TP=9, TN=5` (`1.0`)
  - `Phase 12`: `21` cases (`3` excl), rule `TP=16, FP=0, TN=5, FN=0`, case `TP=16, TN=5` (`1.0`)
  - `Phase 13`: `24` cases (`3` excl), rule `TP=18, FP=0, TN=7, FN=0`, case `TP=17, TN=7` (`1.0`)
  - `Phase 14`: `13` cases (`3` excl), rule `TP=35, FP=0, TN=6, FN=0`, case `TP=7, TN=6` (`1.0`)
  - `Phase 15`: `10` cases (`3` excl), rule `TP=43, FP=0, TN=5, FN=0`, case `TP=5, TN=5` (`1.0`)
  - `Phase 16`: `6` cases (`3` excl), rule `TP=14, FP=0, TN=3, FN=0`, case `TP=3, TN=3` (`1.0`)

---

## 5. Performance Baseline (Measured, `runs=1`)

- **Phase 15 (`P15_PERF`, 100/250/500/1000 files):** `190.72 / 518.36 / 1056.54 / 2176.12 ms`, peak memory `540.17 / 1193.36 / 2348.61 / 4447.84 KiB`, `0` duplicate index builds.
- **Phase 16 (`P16_PERF`, 100/250/500/1000 circular cross-file files):** `222.58 / 583.00 / 1288.39 / 2447.87 ms`, peak memory `672.78 / 1442.38 / 2872.98 / 5671.99 KiB`, `0` duplicate index builds.

---

## 6. Security & Reliability Review

- Zero `eval`, `exec`, `__import__`, `importlib.import_module`, or `subprocess` execution of analyzed code (`eval(` in `javascript_analysis_service.py` is solely a regex/description string for JS `eval()` detection).
- `path_security.py` (`16` symlink/resolve checks) and `file_discovery_service.py` (`6` symlink checks) prevent traversal and enforce `512 KiB` / `4 MiB` limits (`code_analysis_service.py`: `7` limit checks).

---

## 7. Prioritized Phase 17 Opportunity Analysis (Evidence-Backed)

1. **JS/TS Arrow-Function & Method Data-Flow Coverage (`runtime_analysis_service.py`, `interprocedural_analysis_service.py`):** Current `fn_re` matches `function name(...)` declarations only, missing `const fn = (...) => { ... }` and class methods. *Proposed:* Add arrow/method summary extraction with positive/negative React hook & TS handler tests.
2. **Resolve `DJANGO005` Rule ID Collision (`framework_analysis_service.py` vs `project_graph_service.py`):** Split or unify rule ID ownership cleanly without breaking Phase 13 tests.
3. **Fullstack `axios` Window & Dead-Branch Cleanup (`fullstack_integration_service.py`):** Bound `axios` property-access windows like `fetch`, extract `axios` auth headers/credentials, and remove the unreachable `AUTH003` `elif` at `L1560-1576`.
4. **Django `include()` & `re_path()` Prefix Resolution (`fullstack_integration_service.py`):** Resolve `include('app.urls')` prefixes for full-stack contract matching.
5. **Intraprocedural Alias & Nested Async State Precision (`runtime_analysis_service.py`):** Extend `PY017`–`PY024` / `ASYNC004` across `match/case`, `try/with` nested `await`, and simple local variable aliasing.
6. **Multi-File / Real-World-Pattern Benchmark Suite:** Expand Phase 17 benchmarks beyond minimal synthetic snippets to include multi-module React + FastAPI/Django repositories with realistic edge cases.
