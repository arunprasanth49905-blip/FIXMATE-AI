# FIXMATE AI — Phase 17 Implementation Plan

**Project:** `D:\FIXMATE-AI`
**Branch:** `main`
**Baseline HEAD:** `ad0ede236b26938e8f7ddacd2f2fe75a4d7f02e8` (`origin/main` synchronized)
**Preserved Baseline Audit:** `FIXMATE_AI_PHASE_17_BASELINE_AUDIT.md`

---

## Subphase Plan (Phases 17.1–17.12)

1. **Phase 17.1 — JS/TS Semantic Data-Flow Intelligence (`runtime_analysis_service.py`, `interprocedural_analysis_service.py`):**
   - Extend function discovery beyond `function name(...)` to arrow functions (`const fn = (params) => { ... }`, `export const fn = async (...) => { ... }`) and class/static/async methods & constructors (`class C { async get() { ... } }`), enabling `JS-W019`–`TS-W026` and `JS-DF001`–`TS-DF004` on modern React/TS codebases without changing existing rule IDs or firing on safely guarded / `?.` / `??` / `void` patterns.
2. **Phase 17.2 — Python Advanced Semantic Precision (`runtime_analysis_service.py`):**
   - Support `ast.Match` (`match/case`) definite-assignment & termination handling in `_walk_block` / `_stmt_terminates`, local variable aliasing (`b = a`), and `ASYNC004` check-then-act inside nested `try`/`with` blocks.
3. **Phase 17.3 — Cross-File & Interprocedural Analysis (`interprocedural_analysis_service.py`):**
   - Add conservative class-method summary resolution (`class C: def find(...)` + `C().find(...)` / `obj.find(...)` where `obj = C()` is locally typed) and multi-hop bounded re-export support (`depth <= _MAX_CALL_DEPTH`), preserving `target_file_ids`, cycle safety, and ambiguous suffix conservatism.
4. **Phase 17.4 — Framework Rule Ownership & Precision (`project_graph_service.py`):**
   - Resolve the `DJANGO005` duplicate rule-ID collision discovered in `FIXMATE_AI_PHASE_17_BASELINE_AUDIT.md`: keep `DJANGO005` owned exclusively by `framework_analysis_service.py` (`Django ModelForm fields='__all__'`), and re-assign `project_graph_service.py`'s cross-file Django unguarded `request.POST[...]` finding to a unique `DJANGO006` (updating `test_phase13_frameworks.py` / `test_phase13_benchmarks.py` only if they assert the cross-file ID, preserving all 25 `framework_analysis_service.py` rules!).
5. **Phase 17.5 — Full-Stack API & Auth Intelligence (`fullstack_integration_service.py`):**
   - Bound `axios` property-access windows at the next `fetch`/`axios` call (matching `fetch`), extract `axios` `headers: { Authorization }` / `withCredentials` config, remove the unreachable duplicate `AUTH003` branch (`L1560-1576`), and add conservative Django `include('app.urls')` prefix & `re_path()` route extraction.
6. **Phase 17.6 — Runtime Resource & Async Reliability (`runtime_analysis_service.py`):**
   - Refine nested `async with` / `try...finally` cancellation cleanup and ensure resources opened inside `async def` without `async with`/`finally` report conservative `PY021`/`RES001` without flagging returned or context-managed handles.
7. **Phase 17.7–17.8 — Normalization & Performance:**
   - Verify deterministic finding IDs/ordering, `target_file_ids` isolation, `0` duplicate `ModuleIndex` builds, and target `< 2,500 ms` at 1,000 files on `run_phase17_performance_suite(runs=3)` without weakening accuracy or Phase 13/15 assertions.
8. **Phase 17.9–17.12 — Benchmarks, Repair Lifecycle, Frontend Compatibility & Final Audit:**
   - Create `backend/tests/test_phase17_js_ts_semantics.py`, `backend/tests/test_phase17_python_semantics.py`, `backend/tests/test_phase17_framework_fullstack.py`, and `backend/tests/test_phase17_benchmarks.py` (with `>= 3` positive & `>= 3` negative cases per improved area, repair lifecycle `detect -> rollback`, and 100–1,000 file scaling), run full backend + frontend Vitest + `tsc -b` + `vite build`, and produce `FIXMATE_AI_PHASE_17_PROGRESS_REPORT.md`, `FIXMATE_AI_PHASE_17_BENCHMARK_REPORT.md`, and `FIXMATE_AI_PHASE_17_FINAL_REPORT.md`.
