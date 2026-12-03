"""Phase 7.2 & Section 9: Expanded multi-rule benchmarks and 100-1000 file performance suite."""

from collections import Counter, defaultdict
import time
import tracemalloc
from typing import Any

from app.models.project_file import ProjectFile
from app.services.project_graph_service import ProjectGraphService
from app.services.static_analysis_service import StaticAnalysisService
from app.services.symbol_index_service import ModuleIndex, SymbolIndexService
from tests.test_detection_benchmarks import _compute_metrics_dict

# Each tuple: (case_id, language, source_code, expected_rule_ids)
_SINGLE_FILE_CASES: list[tuple[str, str, str, list[str]]] = [
    # --- Python positive (3+ variations per Phase 7.3 & core rule) ---
    ("py001_pos_1", "Python", "def bad(:\n    pass\n", ["PY001"]),
    ("py001_pos_2", "Python", "if True\n    x = 1\n", ["PY001"]),
    ("py001_pos_3", "Python", "x = [1, 2\n", ["PY001"]),
    ("py002_pos_1", "Python", "def f():\n    try:\n        return 1\n    except:\n        return 0\n", ["PY002"]),
    ("py002_pos_2", "Python", "try:\n    int('a')\nexcept:\n    x = 1\n", ["PY002"]),
    ("py002_pos_3", "Python", "def g():\n    try:\n        pass\n    except:\n        pass\n", ["PY002"]),
    ("py004_pos_1", "Python", "def f(a=[]):\n    return a\n", ["PY004"]),
    ("py004_pos_2", "Python", "def g(cfg={}):\n    return cfg\n", ["PY004"]),
    ("py004_pos_3", "Python", "def h(seen={1}):\n    return seen\n", ["PY004"]),
    ("py014_pos_1", "Python", "def a():\n    y = x + 1\n    x = 2\n    return y + x\n", ["PY014"]),
    ("py014_pos_2", "Python", "def b(flag: bool):\n    if flag:\n        v = 1\n    return v\n", ["PY014"]),
    ("py014_pos_3", "Python", "def c():\n    k += 1\n    return k\n", ["PY014"]),
    ("py011_pos_1", "Python", "def d():\n    return 1\n    return 2\n", ["PY011"]),
    ("py011_pos_2", "Python", "def e():\n    raise RuntimeError('x')\n    return 1\n", ["PY011"]),
    ("py011_pos_3", "Python", "def f(xs):\n    for i in xs:\n        continue\n        _ = i\n", ["PY011"]),
    ("py015_pos_1", "Python", "async def w():\n    return 1\nasync def r():\n    w()\n", ["PY015"]),
    ("py015_pos_2", "Python", "async def fetch():\n    return 2\nasync def run():\n    fetch()\n", ["PY015"]),
    ("py015_pos_3", "Python", "class C:\n    async def step(self):\n        return 1\n    async def go(self):\n        self.step()\n", ["PY015"]),
    # --- Python negative (clean variations) ---
    ("py_neg_1", "Python", "def ok(items: list[int] | None = None) -> list[int]:\n    return items or []\n", []),
    ("py_neg_2", "Python", "def safe_if(flag: bool) -> int:\n    if flag:\n        return 1\n    val = 2\n    return val\n", []),
    ("py_neg_3", "Python", "async def task() -> int:\n    return 1\nasync def main() -> int:\n    return await task()\n", []),
    # --- JavaScript positive & negative ---
    ("js001_pos_1", "JavaScript", "function f( { return 1; }\n", ["JS001"]),
    ("js001_pos_2", "JavaScript", "const s = 'unterminated;\n", ["JS001"]),
    ("js001_pos_3", "JavaScript", "const t = `open;\n", ["JS001"]),
    ("js010_pos_1", "JavaScript", "const a = 1;\na = 2;\n", ["JS010"]),
    ("js010_pos_2", "JavaScript", "const b = 10;\nb += 5;\n", ["JS010"]),
    ("js010_pos_3", "JavaScript", "export const c = 3;\nc = 4;\n", ["JS010"]),
    ("js011_pos_1", "JavaScript", "const x = 1;\nconst x = 2;\n", ["JS011"]),
    ("js011_pos_2", "JavaScript", "let y = 1;\nlet y = 2;\n", ["JS011"]),
    ("js011_pos_3", "JavaScript", "const z = 1;\nlet z = 2;\n", ["JS011"]),
    ("js012_pos_1", "JavaScript", "return 1;\n", ["JS012"]),
    ("js012_pos_2", "JavaScript", "const a = 1;\nreturn a;\n", ["JS012"]),
    ("js012_pos_3", "JavaScript", "  return false;\n", ["JS012"]),
    ("js_neg_1", "JavaScript", "const obj = { a: 1 };\nexport function ok() { return obj.a; }\n", []),
    ("js_neg_2", "JavaScript", "export function f1() { const v = 1; return v; }\nexport function f2() { const v = 2; return v; }\n", []),
    ("js_neg_3", "JavaScript", "let count = 0;\ncount += 1;\nexport const res = count === 1;\n", []),
    # --- TypeScript positive & negative ---
    ("ts101_pos_1", "TypeScript", "// @ts-ignore\nexport const a = 1;\n", ["TS101"]),
    ("ts101_pos_2", "TypeScript", "// @ts-nocheck\nexport const b = 2;\n", ["TS101"]),
    ("ts101_pos_3", "TypeScript", "/* @ts-ignore */\nexport const c = 3;\n", ["TS101"]),
    ("ts102_pos_1", "TypeScript", "export function f(x: any): number { return 1; }\n", ["TS102"]),
    ("ts102_pos_2", "TypeScript", "export const v = (1 as any);\n", ["TS102"]),
    ("ts102_pos_3", "TypeScript", "export function g(): any { return null; }\n", ["TS102"]),
    ("ts010_pos_1", "TypeScript", "const k = 1;\nk = 2;\n", ["TS010"]),
    ("ts011_pos_1", "TypeScript", "const m = 1;\nconst m = 2;\n", ["TS011"]),
    ("ts012_pos_1", "TypeScript", "return 42;\n", ["TS012"]),
    ("ts_neg_1", "TypeScript", "export function fmt(x: string): string;\nexport function fmt(x: number): string;\nexport function fmt(x: string | number): string { return String(x); }\n", []),
    ("ts_neg_2", "TypeScript", "export const safe = (n: number): number => n * 2;\n", []),
    ("ts_neg_3", "TypeScript", "export const jsx = (label: string) => (<div>{label}</div>);\n", []),
]


def run_phase7_expanded_benchmark() -> dict[str, Any]:
    """Run deterministic Phase 7 single-file + cross-file benchmark report."""
    static_svc = StaticAnalysisService()
    graph_svc = ProjectGraphService()

    overall = Counter(tp=0, fp=0, tn=0, fn=0)
    by_lang: dict[str, Counter[str]] = defaultdict(Counter)
    by_rule: dict[str, Counter[str]] = defaultdict(Counter)
    t_start = time.perf_counter()

    for _cid, lang, src, exp_rules in _SINGLE_FILE_CASES:
        findings, _ = static_svc.analyze_file(lang, src)
        exp_c = Counter(exp_rules)
        act_c = Counter(f.rule_id for f in findings if f.rule_id)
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
        if not exp_rules and not findings:
            overall["tn"] += 1
            by_lang[lang]["tn"] += 1

    # Cross-file multi-project cases (3+ positive & negative across GRAPH001-004, PY013, SEM001)
    def make_pf(fid: int, path: str, lang: str) -> ProjectFile:
        return ProjectFile(id=fid, project_id=1, relative_path=path, language=lang, size_bytes=100, status="active")

    cross_cases: list[tuple[str, list[ProjectFile], dict[int, str], list[str]]] = [
        (
            "cf_pos_py_methods_and_missing",
            [make_pf(1, "u.py", "Python"), make_pf(2, "c.py", "Python")],
            {
                1: "class Svc:\n    @staticmethod\n    def add(a: int, b: int) -> int:\n        return a + b\n",
                2: "from u import Svc, nope\ndef go():\n    return Svc.add(1) + (0 if nope else 0)\n",
            },
            ["GRAPH003", "PY013"],
        ),
        (
            "cf_pos_ts_arrow_and_missing",
            [make_pf(1, "src/u.ts", "TypeScript"), make_pf(2, "src/c.ts", "TypeScript")],
            {
                1: "export const mul = (a: number, b: number): number => a * b;\nexport const unusedArrow = (x: number): number => x;\n",
                2: "import { mul, missingSym } from './u';\nexport function go(): number { return mul(1) + (missingSym ? 0 : 0); }\n",
            },
            ["GRAPH003", "GRAPH004", "SEM001"],
        ),
        (
            "cf_pos_cycle_and_missing_mod",
            [make_pf(1, "a.py", "Python"), make_pf(2, "b.py", "Python")],
            {
                1: "from b import fb\nfrom .ghost import x\ndef fa():\n    return fb() + x\n",
                2: "from a import fa\ndef fb():\n    return fa()\n",
            },
            ["GRAPH001", "GRAPH002"],
        ),
        (
            "cf_neg_clean_py_barrel",
            [
                make_pf(1, "pkg/__init__.py", "Python"),
                make_pf(2, "pkg/impl.py", "Python"),
                make_pf(3, "main.py", "Python"),
            ],
            {
                1: "from .impl import calc\n",
                2: "def calc(a: int, b: int = 0) -> int:\n    return a + b\n",
                3: "from pkg import calc\ndef run() -> int:\n    return calc(5)\n",
            },
            [],
        ),
        (
            "cf_neg_clean_ts_default_and_arrow",
            [make_pf(1, "src/u.ts", "TypeScript"), make_pf(2, "src/app.ts", "TypeScript")],
            {
                1: "export default function defFn(a: number): number { return a; }\nexport const sq = (x: number): number => x * x;\n",
                2: "import defFn, { sq } from './u';\nexport function run(): number { return defFn(1) + sq(2); }\n",
            },
            [],
        ),
    ]

    for _cid, pfs, srcs, exp_rules in cross_cases:
        g_by_file, _ = graph_svc.analyze_dependencies(pfs, srcs, is_full_project=True)
        all_g = [item for items in g_by_file.values() for item in items]
        exp_c = Counter(exp_rules)
        act_c = Counter(f.rule_id for f in all_g if f.rule_id)
        for rid in set(exp_c) | set(act_c):
            tp = min(exp_c.get(rid, 0), act_c.get(rid, 0))
            fp = max(0, act_c.get(rid, 0) - exp_c.get(rid, 0))
            fn = max(0, exp_c.get(rid, 0) - act_c.get(rid, 0))
            overall["tp"] += tp
            overall["fp"] += fp
            overall["fn"] += fn
            by_lang["Cross-File"]["tp"] += tp
            by_lang["Cross-File"]["fp"] += fp
            by_lang["Cross-File"]["fn"] += fn
            by_rule[rid]["tp"] += tp
            by_rule[rid]["fp"] += fp
            by_rule[rid]["fn"] += fn
        if not exp_rules and not all_g:
            overall["tn"] += 1
            by_lang["Cross-File"]["tn"] += 1

    latency_ms = round((time.perf_counter() - t_start) * 1000, 2)
    return {
        "case_count": len(_SINGLE_FILE_CASES) + len(cross_cases),
        "excluded_count": 0,
        "latency_ms": latency_ms,
        "overall": _compute_metrics_dict(overall["tp"], overall["fp"], overall["tn"], overall["fn"]),
        "by_language": {
            k: _compute_metrics_dict(c["tp"], c["fp"], c["tn"], c["fn"]) for k, c in sorted(by_lang.items())
        },
        "by_rule": {
            k: _compute_metrics_dict(c["tp"], c["fp"], 0, c["fn"]) for k, c in sorted(by_rule.items())
        },
    }


def run_large_project_performance_suite() -> list[dict[str, Any]]:
    """Deterministic Section 9 performance benchmark across 100, 250, 500, and 1,000 files."""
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
            pfiles.append(
                ProjectFile(
                    id=fid,
                    project_id=1,
                    relative_path=rel,
                    language=lang,
                    size_bytes=len(src.encode("utf-8")),
                    status="active",
                )
            )
            srcs[fid] = src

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
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
        _cur_mem, peak_mem = tracemalloc.get_traced_memory()
        tracemalloc.stop()

        results.append(
            {
                "files": total_files,
                "runtime_ms": elapsed_ms,
                "peak_memory_kib": round(peak_mem / 1024, 2),
                "module_index_builds": build_count,
                "duplicate_index_builds": build_count - total_files,
                "edge_count": sum(len(v) for v in edges.values()),
                "findings_produced": findings_count,
            }
        )
    return results


def test_phase7_expanded_benchmark_and_scalability() -> None:
    report1 = run_phase7_expanded_benchmark()
    report2 = run_phase7_expanded_benchmark()
    assert report1["overall"] == report2["overall"]
    assert report1["by_rule"] == report2["by_rule"]
    assert report1["overall"]["precision"] >= 0.95
    assert report1["overall"]["recall"] >= 0.95

    perf = run_large_project_performance_suite()
    assert [row["files"] for row in perf] == [100, 250, 500, 1000]
    for row in perf:
        assert row["duplicate_index_builds"] == 0
        assert row["runtime_ms"] < 15000
