# FIXMATE AI — Phase 16.0 & 16.1 Baseline & Architecture Audit (Read-Only)

**Project:** `D:\FIXMATE-AI`
**Branch:** `main`
**HEAD:** `a0efd95a92b0eba1ab6f13dc0afe384671910a1e` (`origin/main` synchronized)
**Working Tree:** Clean (no modified, staged, or untracked files)

---

## 1. Environment & Baseline Verification (Phase 16.0)

- **Python:** `3.13.7` | **Node.js:** `v24.19.0` | **npm:** `11.17.0`
- **Rule Registry Inventory:** `148` rules across 8 analysis services (`python_analysis_service.py`: 15, `javascript_analysis_service.py`: 22, `typescript_analysis_service.py`: 4, `framework_analysis_service.py`: 25, `project_graph_service.py`: 7, `fullstack_integration_service.py`: 31 explicit + 4 shared, `runtime_analysis_service.py`: 43, `gemini_analysis_service.py`: 1).
- **Backend Baseline (`python -m pytest -q`, `task-2600`):** `165 passed, 2 skipped, 2 warnings in 179.88s` (zero failures).
- **Frontend Baseline (`task-2601`):** `13 passed (13)` in `16.97s`; `tsc -b && vite build` (`2914` modules transformed, `built in 46.27s`, exit code `0`).

---

## 2. Architecture Limitations Identified (Phase 16.1)

1. **Function Summaries & Argument-to-Parameter Nullability:** Existing rules (`PY017`–`PY024`) are strictly intraprocedural, and `XRT002` only flags direct `fn(...).attr` chaining across modules. Multi-line assignments (`u = get_user(id); return u.email`), intra-module helper calls, and passing `None`/nullable values into callees that unconditionally dereference their parameter are missed.
2. **Transitive Return & Validation Propagation:** Nullable returns propagated through wrapper functions (`def wrap(): return inner()`), re-export chains (`from pkg import fn`), or optional Pydantic/FastAPI model fields passed to unsafe helpers are not tracked across a bounded call graph.
3. **Indirect Async & Resource Ownership:** `PY023` only flags bare expression calls (`coro()`), missing `c = coro(); return c.val`. Intra-module resource factories (`fh = open_log()`) are excluded from `PY021` (since they return the handle) and not checked at intra-module call sites.
4. **JS/TS Interprocedural Data-Flow:** `JS-W019`–`TS-W026` inspect single functions in isolation and do not build function summaries for nullable returns, parameter dereferences, unawaited `async` calls assigned to variables (`const p = load(); p.id`), or cross-module JS/TS imports.

---

## 3. Bounded Interprocedural Design (Phase 16.2)

Create `backend/app/services/interprocedural_analysis_service.py` wired into `ProjectGraphService.analyze_dependencies` after `analyze_runtime_behavior(...)`:
- Reuses `ModuleIndex` objects without rebuilding ASTs or module indexes.
- Builds bounded **Function Summaries** (`max_call_depth = 4`, cycle-safe via `visiting` set): `may_return_none`, `param_dereferenced`, `returns_resource`, `is_async`, `propagates_return_from`, `sink_params`.
- Resolves intra-module, cross-module (using $O(1)$ `py_by_suffix` / TS/JS path lookup), and single-hop re-export chains deterministically.
- Respects `target_file_ids` filtering and skips ambiguous multi-candidate suffixes conservatively unless exact match resolves uniquely.
- Introduces 14 non-colliding rules: `DF001`–`DF006` (Python/Cross-file/Framework) and `JS-DF001`–`JS-DF004`, `TS-DF001`–`TS-DF004` (JS/TS).
