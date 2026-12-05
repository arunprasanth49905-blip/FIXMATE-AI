# FIXMATE AI — Phase 18.8: Performance and Reliability Report

## 1. Backend Analysis Scaling (Measured, `run_phase17_performance_suite(runs=3)`)

| Files | Median Graph/Semantic Runtime (ms) | Median Full Pipeline w/ `tracemalloc` (ms) | Median Peak Memory (KiB) | Duplicate Index Builds |
| ---: | ---: | ---: | ---: | ---: |
| 100 | 86.80 | 588.59 | 762.13 | 0 |
| 250 | 252.50 | 1421.43 | 1700.16 | 0 |
| 500 | 575.01 | 3414.61 | 3368.16 | 0 |
| 1000 | 1050.21 | 7035.21 | 6649.64 | 0 |

- **1,000-File Graph/Semantic Pipeline:** `1050.21 ms` (`~1.05 ms/file`), enabled by O(1) Python top-level root lookup (`SymbolIndexService.build_python_top_roots`) and guarded AST walks.
- **Gemini Timeouts & Recovery:** `gemini_timeout_seconds=15` (bounded 1–120s); backend starts and runs full static analysis even when `GEMINI_API_KEY` is unset or Gemini fails.

## 2. Frontend Build & Runtime Performance (Measured)
- **Vitest Suite (`npm.cmd test -- --run`):** `15 passed (15)` in `12.23s`.
- **Production Build (`tsc -b && vite build`):** `2915` modules transformed in `32.25s`.
- **Large Asset Note:** Vite emits a chunk-size warning for `dist/assets/index-*.js` (`4,597.00 kB`, gzip `1,200.30 kB`) and `ts.worker-*.js` (`7,087.86 kB`) due to bundled Monaco Editor language workers.
