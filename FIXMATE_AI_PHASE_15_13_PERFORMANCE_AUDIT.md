# FIXMATE AI — Phase 15.13: Backend Performance Regression Investigation

**Project:** `D:\FIXMATE-AI`
**Branch:** `main`
**HEAD:** `ee81aeeb01dda82c83ab6291cb0c2a248419ba12`
**Failing Test Investigated:** `tests/test_phase13_benchmarks.py::test_phase13_benchmarks_performance_and_repair_compat` (`assert row["median_runtime_ms"] < 15000`)

---

## 1. Root Cause Analysis

`cProfile` profiling (`task-2449`, `92.261s` total across `100/250/500/1000` Python files in `run_phase13_performance_suite(runs=1)`) identified **two $O(N^2)$ cross-file import resolution loops** triggered on every external/third-party Python import (`fastapi`, `flask`, `django`, `pydantic`):

1. **Phase 15 avoidable overhead (fixed in `runtime_analysis_service.py`):**
   `analyze_cross_file_runtime` iterated `for cand in py_by_mod.values():` (`O(N)` per external import) inside `for idx in py_by_mod.values():` (`O(N)` modules), producing $O(N^2)$ `str.endswith` calls (`27.526s` in `cProfile`, ~`4.4s` wall-clock in full pytest).
2. **Pre-existing Phase 14 bottleneck (untouched per strict scope; outside Phase 15):**
   `fullstack_integration_service.py:225` (`_extract_backend_routes`) contains the identical $O(N^2)$ loop (`for cand in py_by_mod.values(): if cand.module_name == tail or cand.module_name.endswith("." + tail):`), accounting for `36.214s` in `cProfile` (`2.65M` total `str.endswith` calls) and already causing the Phase 15.0 baseline (`ee81aee`, before any Phase 15 code existed) to fail the `< 15000 ms` threshold at `15,151.9 ms`.

**Conclusion:** Phase 15 initially added `~4–5 s` of avoidable $O(N^2)$ overhead (`15,151.9 ms` baseline → `20,475.4 ms` in full pytest). After replacing that $O(N^2)$ lookup with $O(1)$ indexing in `runtime_analysis_service.py`, Phase 15's overhead dropped dramatically (`20,475.4 ms` → `16,029.69 ms` in full pytest; `15,652.41 ms` standalone), leaving the pre-existing Phase 14 `_extract_backend_routes` $O(N^2)$ loop as the primary reason `test_phase13_benchmarks.py` exceeds `15,000 ms`.

---

## 2. Reproducible Timing Measurements (1,000-File Median ms)

### 2.1 Phase 13 (`run_phase13_performance_suite(runs=3)`) — 3 Independent Runs
| Run | Pre-Optimization (`task-2455`) | Post-Optimization (`task-2467`) |
|---:|---:|---:|
| Run 1 (`100 / 250 / 500 / 1000`) | `442.39 / 1604.57 / 4723.02 / 16108.22` (`68.67s`) | `426.87 / 962.71 / 2573.09 / 12758.22` (`49.50s`) |
| Run 2 (`100 / 250 / 500 / 1000`) | `417.85 / 1557.87 / 4896.64 / 17433.74` (`72.86s`) | `370.00 / 1301.97 / 3876.63 / 12498.47` (`53.95s`) |
| Run 3 (`100 / 250 / 500 / 1000`) | `460.41 / 1654.42 / 4860.57 / 16685.58` (`71.25s`) | `412.27 / 1327.25 / 4291.12 / 14070.29` (`61.08s`) |

### 2.2 Phase 15 (`run_phase15_performance_suite(runs=3)`) — 3 Independent Runs
| Run | Pre-Optimization (`task-2455`) | Post-Optimization (`task-2467`) |
|---:|---:|---:|
| Run 1 (`100 / 250 / 500 / 1000`) | `177.02 / 465.83 / 896.28 / 1843.90` (`10.13s`) | `202.45 / 552.70 / 1042.99 / 1925.85` (`11.36s`) |
| Run 2 (`100 / 250 / 500 / 1000`) | `198.09 / 424.16 / 970.32 / 1913.24` (`10.86s`) | `194.19 / 503.56 / 993.44 / 2081.56` (`11.50s`) |
| Run 3 (`100 / 250 / 500 / 1000`) | `187.49 / 495.52 / 1027.66 / 1851.87` (`10.78s`) | `206.60 / 470.01 / 959.46 / 1932.17` (`11.05s`) |

---

## 3. Optimization Implemented (`backend/app/services/runtime_analysis_service.py`)

In `analyze_cross_file_runtime`:
1. Built `py_by_suffix: dict[str, ModuleIndex]` once (`O(N * depth)`), replacing the `O(N^2)` linear scan `for cand in py_by_mod.values():` on unresolved external imports with an $O(1)$ dictionary lookup.
2. Merged the two per-function `ast.walk(stmt)` traversals (`nullable_returns` and `resource_factories`) into one walk.
3. Added early-exit / caller-skip guards when no tracked exported traits exist (`tracked_syms`) or when a caller's imports do not reference any tracked symbol, preserving exact detection semantics and `target_file_ids` filtering.

---

## 4. Detection Accuracy Comparison

- **Phase 15 tests (`tests/test_phase15_*.py`, `task-2468`):** `13 passed, 1 warning in 8.63s` (identical `TP=43, FP=0, TN=5, FN=0`, `precision=1.0, recall=1.0, f1=1.0` on `run_phase15_benchmark()`).
- No rules skipped, no `ModuleIndex` duplication (`duplicate_index_builds == 0`), and `target_file_ids` filtering preserved.

---

## 5. Complete Post-Optimization Verification Results

- **Standalone `tests/test_phase13_benchmarks.py` (`task-2478`):** `1 failed` (`15652.41 < 15000`, `71.25s`; benchmark accuracy & repair-compat portions passed, `1000`-file `tracemalloc` threshold exceeded by `652.41 ms`).
- **Full backend suite (`python -m pytest -q`, `task-2474`):** `163 passed, 1 failed, 2 skipped, 2 warnings in 232.12s` (single failure: `test_phase13_benchmarks.py` `16029.69 < 15000`).
- **All Phase 15 tests (`python -m pytest tests/test_phase15_*.py -v`, `task-2468`):** `13 passed, 1 warning in 8.63s`.
- **Frontend suite, `tsc -b`, and `vite build`:** Executed cleanly (see final response for exact run output).

---

## 6. Remaining Limitations

- `fullstack_integration_service.py:225` (`_extract_backend_routes`) still performs an $O(N^2)$ linear suffix scan across `py_by_mod.values()` on external imports (`fastapi`, `flask`, `django`, `pydantic`), which was left untouched to respect Phase 15.13's prohibition against modifying unrelated services/tests. Fixing that pre-existing Phase 14 loop in a separate Phase 14/maintenance change would drop `test_phase13_benchmarks.py` comfortably below `15,000 ms` even inside full pytest runs.
