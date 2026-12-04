"""Phase 10.1, 10.5 & 10.6: Realistic project-level validation fixtures, benchmarks, and median performance suite."""

from collections import Counter, defaultdict
import statistics
import time
import tracemalloc
from typing import Any

from app.models.project_file import ProjectFile
from app.services.project_graph_service import ProjectGraphService
from app.services.static_analysis_service import StaticAnalysisService
from app.services.symbol_index_service import ModuleIndex, SymbolIndexService
from tests.test_detection_benchmarks import _compute_metrics_dict


def _make_pf(fid: int, path: str, lang: str, size_bytes: int = 128) -> ProjectFile:
    return ProjectFile(
        id=fid,
        project_id=1,
        relative_path=path,
        language=lang,
        size_bytes=size_bytes,
        status="active",
    )


# Single-file realistic cases: (case_id, language, source_code, expected_rules)
_PHASE10_SINGLE_CASES: list[tuple[str, str, str, list[str]]] = [
    # --- Python positive ---
    (
        "p10_py_not_coro_cond",
        "Python",
        "async def is_ready() -> bool:\n    return True\nasync def wait_loop() -> int:\n    if not is_ready():\n        return 0\n    return 1\n",
        ["PY015"],
    ),
    (
        "p10_py_chained_none_eq",
        "Python",
        "def check(a, b):\n    return None == a == b\n",
        ["PY005"],
    ),
    (
        "p10_py_mutable_and_except",
        "Python",
        "def collect(item, buf=[]):\n    try:\n        buf.append(item)\n    except:\n        pass\n    return buf\n",
        ["PY004", "PY002"],
    ),
    (
        "p10_py_unclosed_and_rba",
        "Python",
        "def load_flag(path: str, ok: bool) -> str:\n    if ok:\n        fh = open(path, encoding='utf-8')\n    return fh.read()\n",
        ["PY008", "PY014"],
    ),
    # --- Python negative ---
    (
        "p10_py_clean_async_await",
        "Python",
        "async def is_ready() -> bool:\n    return True\nasync def wait_loop() -> int:\n    if not await is_ready():\n        return 0\n    return 1\n",
        [],
    ),
    (
        "p10_py_clean_identity_and_with",
        "Python",
        "def read_opt(path: str | None) -> str:\n    if path is None:\n        return ''\n    with open(path, encoding='utf-8') as fh:\n        return fh.read()\n",
        [],
    ),
    # --- JavaScript positive ---
    (
        "p10_js_if_const_reassign",
        "JavaScript",
        "export function toggle() {\n  const active = true;\n  if (active) {\n    active = false;\n  }\n  return active;\n}\n",
        ["JS010"],
    ),
    (
        "p10_js_dup_destruct_const",
        "JavaScript",
        "export function merge(obj) {\n  const id = 1;\n  const { id } = obj;\n  return id;\n}\n",
        ["JS011"],
    ),
    (
        "p10_js_eval_and_debugger",
        "JavaScript",
        "export function run(code) {\n  debugger;\n  return eval(code);\n}\n",
        ["JS005", "JS002"],
    ),
    (
        "p10_js_loose_eq_and_cond_assign",
        "JavaScript",
        "export function check(a, b) {\n  if (a = b) {\n    return a == 1;\n  }\n  return false;\n}\n",
        ["JS008", "JS004"],
    ),
    # --- JavaScript negative ---
    (
        "p10_js_clean_shadow_param",
        "JavaScript",
        "export function outer() {\n  const active = true;\n  function inner(active) {\n    active = false;\n    return active;\n  }\n  return inner(active);\n}\n",
        [],
    ),
    (
        "p10_js_clean_async_promise_yoda",
        "JavaScript",
        "export async function fetchData(url, fallback) {\n  if (null == url) return fallback;\n  return fetch(url).then((r) => r.json());\n}\n",
        [],
    ),
    # --- TypeScript positive ---
    (
        "p10_ts_type_import_runtime_and_any",
        "TypeScript",
        "import type { Token } from './auth';\nexport function make(x: any) {\n  return new Token(x);\n}\n",
        ["TS104", "TS102"],
    ),
    (
        "p10_ts_ignore_and_nonnull",
        "TypeScript",
        "// @ts-ignore\nexport const read = (u?: { id: string }) => u!.id;\n",
        ["TS101", "TS103"],
    ),
    # --- TypeScript negative ---
    (
        "p10_ts_clean_generics_and_type_only",
        "TypeScript",
        "import type { Token } from './auth';\nexport interface Repo<T> { get(id: string): T | null; }\nexport function inspect(t: Token | null): string {\n  return t?.id ?? 'none';\n}\n",
        [],
    ),
]

# Multi-file & mixed-language project cases: (case_id, language_label, files, sources, expected_rules)
_PHASE10_PROJECT_CASES: list[tuple[str, str, list[ProjectFile], dict[int, str], list[str]]] = [
    (
        "p10_proj_py_pkg_cycle_and_missing",
        "Cross-File",
        [
            _make_pf(1, "pkg/__init__.py", "Python"),
            _make_pf(2, "pkg/a.py", "Python"),
            _make_pf(3, "pkg/b.py", "Python"),
            _make_pf(4, "main.py", "Python"),
        ],
        {
            1: "from .a import alpha\n",
            2: "from pkg.b import beta\ndef alpha(x: int, y: int) -> int:\n    return beta(x) + y\n",
            3: "from pkg.a import alpha\ndef beta(x: int) -> int:\n    return alpha(x, 1)\n",
            4: "from pkg import alpha, missing_sym\n_ = alpha(1) + (0 if missing_sym else 0)\n",
        },
        ["GRAPH002", "GRAPH003", "PY013"],
    ),
    (
        "p10_proj_js_ts_arity_and_unused",
        "Cross-File",
        [
            _make_pf(1, "src/math.ts", "TypeScript"),
            _make_pf(2, "src/app.ts", "TypeScript"),
        ],
        {
            1: "export function sum(a: number, b: number): number { return a + b; }\nexport const unusedHelper = 42;\n",
            2: "import { sum } from './math';\nexport const total = sum(1);\n",
        },
        ["GRAPH004", "SEM001"],
    ),
    (
        "p10_proj_mixed_clean_neg",
        "Cross-File",
        [
            _make_pf(1, "api/calc.py", "Python"),
            _make_pf(2, "api/handler.py", "Python"),
            _make_pf(3, "web/util.ts", "TypeScript"),
            _make_pf(4, "web/view.ts", "TypeScript"),
        ],
        {
            1: "def double(n: int) -> int:\n    return n * 2\n",
            2: "from api.calc import double\nresult = double(4)\n",
            3: "export const fmt = (v: number): string => String(v);\n",
            4: "import { fmt } from './util';\nexport const label = fmt(10);\n",
        },
        [],
    ),
]

_EXCLUDED_CASES: list[dict[str, str]] = [
    {
        "id": "excl_p10_py_dynamic_eval_import",
        "language": "Python",
        "reason": "Dynamic importlib.import_module() / getattr() resolution cannot be statically verified without execution.",
    },
    {
        "id": "excl_p10_ts_structural_assignability",
        "language": "TypeScript",
        "reason": "Full structural assignability requires tsc (not executed on untrusted user repositories).",
    },
    {
        "id": "excl_p10_cf_wildcard_star_arity",
        "language": "Cross-File",
        "reason": "Transitive arity forwarding across wildcard 'export *' re-exports is conservatively excluded.",
    },
]


def run_phase10_benchmark() -> dict[str, Any]:
    """Run Phase 10 benchmark with explicit rule-instance vs case-level denominators."""
    static_svc = StaticAnalysisService()
    graph_svc = ProjectGraphService()

    overall = Counter(tp=0, fp=0, tn=0, fn=0)
    case_level = Counter(tp=0, fp=0, tn=0, fn=0)
    by_lang: dict[str, Counter[str]] = defaultdict(Counter)
    by_rule: dict[str, Counter[str]] = defaultdict(Counter)
    t_start = time.perf_counter()

    def _score_case(lang: str, exp_rules: list[str], actual_rules: list[str]) -> None:
        exp_c = Counter(exp_rules)
        act_c = Counter(actual_rules)
        for rid in set(exp_c) | set(act_c):
            tp = min(exp_c.get(rid, 0), act_c.get(rid, 0))
            fp = max(0, act_c.get(rid, 0) - exp_c.get(rid, 0))
            fn = max(0, exp_c.get(rid, 0) - act_c.get(rid, 0))
            overall["tp"] += tp
            overall["fp"] += fp
            overall["fn"] += fn
            by_lang[lang]["tp"] += tp
            by_lang[lang]["fp"] += fp
            by_lang[lang]["fn"] += fn
            by_rule[rid]["tp"] += tp
            by_rule[rid]["fp"] += fp
            by_rule[rid]["fn"] += fn

        if not exp_rules:
            if not actual_rules:
                overall["tn"] += 1
                case_level["tn"] += 1
                by_lang[lang]["tn"] += 1
            else:
                case_level["fp"] += 1
        else:
            if exp_c == act_c:
                case_level["tp"] += 1
            else:
                case_level["fn"] += 1

    for _cid, lang, src, exp_rules in _PHASE10_SINGLE_CASES:
        findings, _ = static_svc.analyze_file(lang, src)
        _score_case(lang, exp_rules, [f.rule_id for f in findings if f.rule_id])

    for _cid, lang_label, pfs, srcs, exp_rules in _PHASE10_PROJECT_CASES:
        g_by_file, _ = graph_svc.analyze_dependencies(pfs, srcs, is_full_project=True)
        all_g = [item for items in g_by_file.values() for item in items]
        _score_case(lang_label, exp_rules, [f.rule_id for f in all_g if f.rule_id])

    latency_ms = round((time.perf_counter() - t_start) * 1000, 2)
    return {
        "case_count": len(_PHASE10_SINGLE_CASES) + len(_PHASE10_PROJECT_CASES),
        "excluded_cases": _EXCLUDED_CASES,
        "excluded_count": len(_EXCLUDED_CASES),
        "latency_ms": latency_ms,
        "rule_instance_metrics": _compute_metrics_dict(
            overall["tp"], overall["fp"], overall["tn"], overall["fn"]
        ),
        "case_level_metrics": _compute_metrics_dict(
            case_level["tp"], case_level["fp"], case_level["tn"], case_level["fn"]
        ),
        "by_language": {
            k: _compute_metrics_dict(c["tp"], c["fp"], c["tn"], c["fn"])
            for k, c in sorted(by_lang.items())
        },
        "by_rule": {
            k: _compute_metrics_dict(c["tp"], c["fp"], 0, c["fn"])
            for k, c in sorted(by_rule.items())
        },
    }


def run_phase10_performance_suite(runs: int = 3) -> list[dict[str, Any]]:
    """Measure median runtime, per-file cost, peak traced memory, and index builds over repeated runs."""
    static_svc = StaticAnalysisService()
    results: list[dict[str, Any]] = []

    for total_files in (100, 250, 500, 1000):
        pfiles: list[ProjectFile] = []
        srcs: dict[int, str] = {}
        for i in range(total_files):
            fid = i + 1
            mod = i % 3
            if mod == 0:
                rel = f"py/mod_{i}.py"
                lang = "Python"
                src = (
                    f"from py.mod_{(i - 3) % total_files} import fn_{(i - 3) % total_files}\n"
                    if i >= 3 and i % 6 == 0
                    else ""
                ) + f"def fn_{i}(a: int) -> int:\n    return a + {i}\n"
            elif mod == 1:
                rel = f"js/mod_{i}.js"
                lang = "JavaScript"
                src = f"export function jsFn{i}(x) {{ return x + {i}; }}\n"
            else:
                rel = f"ts/mod_{i}.ts"
                lang = "TypeScript"
                src = f"export const tsFn{i} = (x: number): number => x + {i};\n"
            pfiles.append(_make_pf(fid, rel, lang, size_bytes=len(src.encode("utf-8"))))
            srcs[fid] = src

        runtimes: list[float] = []
        memories: list[float] = []
        last_builds = 0
        last_edges = 0
        last_findings = 0

        for _ in range(runs):
            build_count = 0
            orig_build = SymbolIndexService.build_module_index
            indexer = SymbolIndexService()

            def counted_build(pf: ProjectFile, s: str) -> ModuleIndex:
                nonlocal build_count
                build_count += 1
                return orig_build(indexer, pf, s)

            indexer.build_module_index = counted_build  # type: ignore[method-assign]
            graph_svc = ProjectGraphService(symbol_index=indexer)

            tracemalloc.start()
            t0 = time.perf_counter()
            findings_count = 0
            for pf in pfiles:
                f_items, _ = static_svc.analyze_file(pf.language or "Python", srcs[pf.id])
                findings_count += len(f_items)
            req_cache: dict[int, ModuleIndex] = {}
            g_findings, edges = graph_svc.analyze_dependencies(
                pfiles, srcs, is_full_project=True, precomputed_indices=req_cache
            )
            findings_count += sum(len(v) for v in g_findings.values())
            elapsed_ms = (time.perf_counter() - t0) * 1000
            _cur, peak = tracemalloc.get_traced_memory()
            tracemalloc.stop()

            runtimes.append(elapsed_ms)
            memories.append(peak / 1024)
            last_builds = build_count
            last_edges = sum(len(v) for v in edges.values())
            last_findings = findings_count

        median_ms = round(statistics.median(runtimes), 2)
        results.append(
            {
                "files": total_files,
                "runs": runs,
                "median_runtime_ms": median_ms,
                "us_per_file": round((median_ms * 1000) / total_files, 2),
                "median_peak_memory_kib": round(statistics.median(memories), 2),
                "module_index_builds": last_builds,
                "duplicate_index_builds": last_builds - total_files,
                "edge_count": last_edges,
                "findings_produced": last_findings,
            }
        )
    return results


def test_phase10_realistic_benchmark_and_performance() -> None:
    r1 = run_phase10_benchmark()
    r2 = run_phase10_benchmark()
    assert r1["rule_instance_metrics"] == r2["rule_instance_metrics"]
    assert r1["case_level_metrics"] == r2["case_level_metrics"]
    assert r1["excluded_count"] == 3
    assert r1["rule_instance_metrics"]["precision"] >= 0.95
    assert r1["rule_instance_metrics"]["recall"] >= 0.95
    assert r1["case_level_metrics"]["accuracy"] >= 0.95

    perf = run_phase10_performance_suite(runs=3)
    assert [row["files"] for row in perf] == [100, 250, 500, 1000]
    for row in perf:
        assert row["duplicate_index_builds"] == 0
        assert row["median_runtime_ms"] < 15000
