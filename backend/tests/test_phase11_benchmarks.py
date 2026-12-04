"""Phase 11.8 & 11.9: Semantic analysis benchmark suite and repeated-run performance validation."""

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


_PHASE11_SINGLE_CASES: list[tuple[str, str, str, list[str]]] = [
    # --- Python positive (data-flow, control-flow, async) ---
    (
        "p11_py_self_assign",
        "Python",
        "def normalize(val: int) -> int:\n    val = val\n    return val\n",
        ["PY016"],
    ),
    (
        "p11_py_boolop_unawaited_coro",
        "Python",
        "async def ready() -> bool:\n    return True\nasync def check(flag: bool) -> int:\n    if flag and ready():\n        return 1\n    return 0\n",
        ["PY015"],
    ),
    (
        "p11_py_rba_and_bare_except",
        "Python",
        "def load(flag: bool) -> int:\n    try:\n        if flag:\n            x = 1\n        return x\n    except:\n        return -1\n",
        ["PY014", "PY002"],
    ),
    # --- Python negative ---
    (
        "p11_py_clean_while_guarded",
        "Python",
        "def process(flag: bool, n: int) -> int:\n    if flag:\n        val = 10\n    i = 0\n    while i < n:\n        if flag:\n            i += val\n        i += 1\n    return i\n",
        [],
    ),
    (
        "p11_py_clean_attr_assign_and_await",
        "Python",
        "class Box:\n    def __init__(self, x: int) -> None:\n        self.x = x\nasync def ready() -> bool:\n    return True\nasync def run(flag: bool) -> bool:\n    return flag and await ready()\n",
        [],
    ),
    # --- JavaScript positive ---
    (
        "p11_js_if_const_and_dup_destruct",
        "JavaScript",
        "export function run(obj) {\n  const mode = 'a';\n  if (mode) {\n    mode = 'b';\n  }\n  const { x } = obj;\n  const [x] = [1];\n  return x;\n}\n",
        ["JS010", "JS011"],
    ),
    (
        "p11_js_same_line_ret_and_loose_eq",
        "JavaScript",
        "export function cmp(a, b) {\n  if (a == 1) { return a; const dead = b; }\n  return b;\n}\n",
        ["JS004", "JS009"],
    ),
    # --- JavaScript negative ---
    (
        "p11_js_clean_nested_scopes_yoda",
        "JavaScript",
        "export function outer(obj) {\n  const { x } = obj;\n  if (null == x) {\n    const x = 1;\n    return x;\n  }\n  return x;\n}\n",
        [],
    ),
    # --- TypeScript positive ---
    (
        "p11_ts_runtime_type_import_and_any",
        "TypeScript",
        "import type { Session } from './auth';\nexport function open(raw: any) {\n  return new Session(raw);\n}\n",
        ["TS104", "TS102"],
    ),
    (
        "p11_ts_ignore_and_nonnull",
        "TypeScript",
        "// @ts-ignore\nexport const idOf = (u?: { id: string }) => u!.id;\n",
        ["TS101", "TS103"],
    ),
    # --- TypeScript negative ---
    (
        "p11_ts_clean_interface_type_import",
        "TypeScript",
        "import type { Role } from './types';\nexport interface RoleApi {\n  Role(id: string): Role;\n}\nexport type Factory = (r: Role | null) => string;\n",
        [],
    ),
]

_PHASE11_PROJECT_CASES: list[tuple[str, str, list[ProjectFile], dict[int, str], list[str]]] = [
    (
        "p11_cf_default_export_arity",
        "Cross-File",
        [
            _make_pf(1, "src/calc.ts", "TypeScript"),
            _make_pf(2, "src/main.ts", "TypeScript"),
        ],
        {
            1: "export default function compute(a: number, b: number): number {\n  return a + b;\n}\n",
            2: "import compute from './calc';\nexport const out = compute(1);\n",
        },
        ["SEM001"],
    ),
    (
        "p11_cf_py_pkg_interproc_and_cycle",
        "Cross-File",
        [
            _make_pf(1, "pkg/__init__.py", "Python"),
            _make_pf(2, "pkg/a.py", "Python"),
            _make_pf(3, "pkg/b.py", "Python"),
            _make_pf(4, "app.py", "Python"),
        ],
        {
            1: "from .a import run_a\n",
            2: "from pkg.b import run_b\ndef run_a(x: int, y: int) -> int:\n    return run_b(x) + y\n",
            3: "from pkg.a import run_a\ndef run_b(x: int) -> int:\n    return run_a(x, 1)\n",
            4: "from pkg import run_a, missing_fn\n_ = run_a(1) + (0 if missing_fn else 0)\n",
        },
        ["GRAPH002", "GRAPH003", "PY013"],
    ),
    (
        "p11_cf_ts_clean_interface_and_default",
        "Cross-File",
        [
            _make_pf(1, "src/math.ts", "TypeScript"),
            _make_pf(2, "src/consumer.ts", "TypeScript"),
        ],
        {
            1: "export default function add(a: number, b: number): number { return a + b; }\n",
            2: "import add from './math';\nexport interface Calc {\n  add(x: number): number;\n}\nexport const total = add(2, 3);\n",
        },
        [],
    ),
]

_EXCLUDED_CASES: list[dict[str, str]] = [
    {
        "id": "excl_p11_py_dynamic_dispatch",
        "language": "Python",
        "reason": "Dynamic getattr()/monkey-patched call targets cannot be resolved statically without execution.",
    },
    {
        "id": "excl_p11_ts_tsc_generics",
        "language": "TypeScript",
        "reason": "Full conditional/mapped generic type evaluation requires tsc (intentionally not executed).",
    },
    {
        "id": "excl_p11_cf_star_arity",
        "language": "Cross-File",
        "reason": "Multi-hop wildcard 'export *' arity forwarding is conservatively excluded.",
    },
]


def run_phase11_benchmark() -> dict[str, Any]:
    """Run Phase 11 benchmark with separate rule-instance and case-level denominators."""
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

    for _cid, lang, src, exp_rules in _PHASE11_SINGLE_CASES:
        findings, _ = static_svc.analyze_file(lang, src)
        _score_case(lang, exp_rules, [f.rule_id for f in findings if f.rule_id])

    for _cid, lang_label, pfs, srcs, exp_rules in _PHASE11_PROJECT_CASES:
        g_by_file, _ = graph_svc.analyze_dependencies(pfs, srcs, is_full_project=True)
        all_g = [item for items in g_by_file.values() for item in items]
        _score_case(lang_label, exp_rules, [f.rule_id for f in all_g if f.rule_id])

    latency_ms = round((time.perf_counter() - t_start) * 1000, 2)
    return {
        "case_count": len(_PHASE11_SINGLE_CASES) + len(_PHASE11_PROJECT_CASES),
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


def run_phase11_performance_suite(runs: int = 3) -> list[dict[str, Any]]:
    """Measure median runtime, per-file cost, peak traced memory, and index builds."""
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


def test_phase11_benchmark_and_performance() -> None:
    r1 = run_phase11_benchmark()
    r2 = run_phase11_benchmark()
    assert r1["rule_instance_metrics"] == r2["rule_instance_metrics"]
    assert r1["case_level_metrics"] == r2["case_level_metrics"]
    assert r1["excluded_count"] == 3
    assert r1["rule_instance_metrics"]["precision"] >= 0.95
    assert r1["rule_instance_metrics"]["recall"] >= 0.95
    assert r1["case_level_metrics"]["accuracy"] >= 0.95

    perf = run_phase11_performance_suite(runs=3)
    assert [row["files"] for row in perf] == [100, 250, 500, 1000]
    for row in perf:
        assert row["duplicate_index_builds"] == 0
        assert row["median_runtime_ms"] < 15000
