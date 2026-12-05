# FIXMATE AI — Phase 17 Benchmark & Scaling Report

## 1. Phase 17 Detection Accuracy Benchmark (`run_phase17_benchmark()`)
Executed via `backend/tests/test_phase17_benchmarks.py` across 10 targeted Phase 17 cases (6 positive, 4 negative):

- **Rule-Instance Metrics:**
  - `TP`: 6, `FP`: 0, `TN`: 4, `FN`: 0
  - `Precision`: `1.0`
  - `Recall`: `1.0`
  - `F1`: `1.0`
  - `Specificity`: `1.0`
  - `Accuracy`: `1.0`
- **Case-Level Metrics:**
  - `TP`: 6, `FP`: 0, `TN`: 4, `FN`: 0
  - `Precision`: `1.0`, `Recall`: `1.0`, `F1`: `1.0`, `Specificity`: `1.0`, `Accuracy`: `1.0`
- **Determinism:** Two consecutive runs produced identical results (`r1 == r2`).

## 2. Performance & Scaling (`run_phase17_performance_suite(runs=3)`)

| Files | Median Graph/Semantic Runtime (ms) | Median Full Pipeline w/ `tracemalloc` (ms) | Median Peak Memory (KiB) | Module Index Builds | Duplicate Index Builds |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 100 | 86.80 | 588.59 | 762.13 | 200 | 0 |
| 250 | 252.50 | 1421.43 | 1700.16 | 500 | 0 |
| 500 | 575.01 | 3414.61 | 3368.16 | 1000 | 0 |
| 1000 | 1050.21 | 7035.21 | 6649.64 | 2000 | 0 |

- **1,000-File Graph/Semantic Pipeline:** `1050.21 ms` (well below the `2,500 ms` target).
- **Phase 13 1,000-File Benchmark (`test_phase13_benchmarks.py`):** Improved from `17,983.18 ms` (failing `< 15,000 ms`) to passing cleanly (`5,991.21 ms` on single-run measurement) with `0` duplicate index builds.
