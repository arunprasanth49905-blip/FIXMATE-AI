"""Phase 9.1: Realistic offline benchmark dataset with explicit ground truth & excluded-case tracking."""

from collections import Counter, defaultdict
import time
from typing import Any

from app.models.project_file import ProjectFile
from app.services.project_graph_service import ProjectGraphService
from app.services.static_analysis_service import StaticAnalysisService
from tests.test_detection_benchmarks import _compute_metrics_dict

# Tuple: (case_id, language, source_code, expected_rules)
_PHASE9_SINGLE_CASES: list[tuple[str, str, str, list[str]]] = [
    # --- Realistic Python positive ---
    ("p9_py_none_lhs", "Python", "def is_missing(val):\n    return None == val\n", ["PY005"]),
    ("p9_py_coro_cond", "Python", "async def ready() -> bool:\n    return True\nasync def poll() -> int:\n    if ready():\n        return 1\n    return 0\n", ["PY015"]),
    ("p9_py_mutable_def", "Python", "class Cache:\n    def put(self, key: str, items=[]) -> list:\n        items.append(key)\n        return items\n", ["PY004"]),
    ("p9_py_bare_except", "Python", "def parse_int(raw: str) -> int:\n    try:\n        return int(raw)\n    except:\n        return -1\n", ["PY002"]),
    ("p9_py_unclosed_file", "Python", "def read_cfg(path: str) -> str:\n    fh = open(path, encoding='utf-8')\n    return fh.read()\n", ["PY008"]),
    ("p9_py_read_before_assign", "Python", "def compute(flag: bool) -> int:\n    if flag:\n        step = 10\n    return step\n", ["PY014"]),
    # --- Realistic Python clean negatives ---
    ("p9_py_clean_inherit", "Python", "class Base:\n    def __init__(self, name: str) -> None:\n        self.name = name\nclass Child(Base):\n    def label(self) -> str:\n        return self.name.upper()\n", []),
    ("p9_py_clean_async_cm", "Python", "import asyncio\nasync def fetch(n: int) -> int:\n    return n * 2\nasync def batch() -> list[int]:\n    t = asyncio.create_task(fetch(3))\n    return [await t]\n", []),
    ("p9_py_clean_comp_guard", "Python", "def summarize(items: list[str], flag: bool) -> list[str]:\n    if flag:\n        cleaned = [s.strip() for s in items if s]\n    if flag:\n        return cleaned\n    return []\n", []),

    # --- Realistic JavaScript positive ---
    ("p9_js_destruct_const", "JavaScript", "export function update(obj) {\n  const { count } = obj;\n  count = 5;\n  return count;\n}\n", ["JS010"]),
    ("p9_js_const_inc", "JavaScript", "export function tick() {\n  const n = 0;\n  n++;\n  return n;\n}\n", ["JS010"]),
    ("p9_js_same_line_ret", "JavaScript", "export function failFast() { return 1; const dead = 2; }\n", ["JS009"]),
    ("p9_js_dup_block", "JavaScript", "export function build() {\n  let mode = 'a';\n  let mode = 'b';\n  return mode;\n}\n", ["JS011"]),
    ("p9_js_empty_catch", "JavaScript", "export async function load(fn) {\n  try { return await fn(); } catch (err) {}\n}\n", ["JS006"]),
    # --- Realistic JavaScript clean negatives ---
    ("p9_js_clean_null_yoda", "JavaScript", "export const isNil = (v) => null == v || undefined != v;\n", []),
    ("p9_js_clean_closure_promise", "JavaScript", "export function makeFetcher(url) {\n  return (opts) => fetch(url, opts).then((r) => r.json()).catch((e) => { throw e; });\n}\n", []),
    ("p9_js_clean_shadow_regex", "JavaScript", "const re = /const x = 1; x++;/;\nexport function run(x) {\n  x = 2;\n  return re.test(String(x));\n}\n", []),

    # --- Realistic TypeScript positive ---
    ("p9_ts_ns_runtime", "TypeScript", "import type * as Types from './types';\nexport const mk = () => new Types.User();\n", ["TS104"]),
    ("p9_ts_inline_type_val", "TypeScript", "import { type Role, check } from './auth';\nexport const isRole = (x: unknown) => (x instanceof Role) && check();\n", ["TS104"]),
    ("p9_ts_any_and_bang", "TypeScript", "export function unsafe(x?: { v: any }) {\n  return x!.v;\n}\n", ["TS102", "TS103"]),
    ("p9_ts_ignore", "TypeScript", "// @ts-ignore\nexport const bad: number = 1;\n", ["TS101"]),
    # --- Realistic TypeScript clean negatives ---
    ("p9_ts_clean_generics_overloads", "TypeScript", "export interface Box<T> { value: T }\nexport function wrap(x: string): Box<string>;\nexport function wrap(x: number): Box<number>;\nexport function wrap<T>(x: T): Box<T> { return { value: x }; }\n", []),
    ("p9_ts_clean_narrowing_ns", "TypeScript", "import type * as Types from './types';\nexport function label(u: Types.User | null): string {\n  return u?.name ?? 'guest';\n}\n", []),
    ("p9_ts_clean_tsx_props", "TypeScript", "export interface Props { title: string; count?: number }\nexport const Card = ({ title, count = 0 }: Props) => (<div>{title}:{count}</div>);\n", []),
]

# Intentionally unsupported / excluded constructs (tracked transparently, never counted as TP/TN)
_EXCLUDED_UNSUPPORTED_CASES: list[dict[str, str]] = [
    {
        "id": "excl_py_dynamic_getattr",
        "language": "Python",
        "reason": "Dynamic __getattr__ symbol resolution cannot be statically verified without code execution.",
    },
    {
        "id": "excl_ts_structural_typecheck",
        "language": "TypeScript",
        "reason": "Full structural type-checking across generic interfaces requires tsc (not executed on untrusted code).",
    },
    {
        "id": "excl_cf_export_star_arity",
        "language": "Cross-File",
        "reason": "SEM001 arity forwarding across wildcard 'export *' chains is conservatively excluded.",
    },
]


def run_phase9_benchmark() -> dict[str, Any]:
    """Run Phase 9 realistic benchmark with independent ground truth and explicit exclusions."""
    static_svc = StaticAnalysisService()
    graph_svc = ProjectGraphService()

    overall = Counter(tp=0, fp=0, tn=0, fn=0)
    by_lang: dict[str, Counter[str]] = defaultdict(Counter)
    by_rule: dict[str, Counter[str]] = defaultdict(Counter)
    t_start = time.perf_counter()

    for _cid, lang, src, exp_rules in _PHASE9_SINGLE_CASES:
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

    def make_pf(fid: int, path: str, lang: str) -> ProjectFile:
        return ProjectFile(id=fid, project_id=1, relative_path=path, language=lang, size_bytes=120, status="active")

    cross_cases: list[tuple[str, list[ProjectFile], dict[int, str], list[str]]] = [
        (
            "p9_cf_py_pkg_barrel_pos",
            [
                make_pf(1, "pkg/__init__.py", "Python"),
                make_pf(2, "pkg/core.py", "Python"),
                make_pf(3, "app.py", "Python"),
            ],
            {
                1: "from .core import process\n",
                2: "def process(a: int, b: int) -> int:\n    return a + b\n",
                3: "from pkg import process, missing_fn\n_ = process(1) + (0 if missing_fn else 0)\n",
            },
            ["GRAPH003", "PY013"],
        ),
        (
            "p9_cf_ts_barrel_cycle_pos",
            [
                make_pf(1, "src/a.ts", "TypeScript"),
                make_pf(2, "src/b.ts", "TypeScript"),
                make_pf(3, "src/ops.ts", "TypeScript"),
            ],
            {
                1: "import { bFn } from './b';\nimport { add } from './ops';\nexport function aFn(): number { return bFn() + add(1); }\n",
                2: "import { aFn } from './a';\nexport function bFn(): number { return aFn(); }\n",
                3: "export const add = (x: number, y: number): number => x + y;\n",
            },
            ["GRAPH002", "SEM001"],
        ),
        (
            "p9_cf_diamond_clean_neg",
            [
                make_pf(1, "shared.py", "Python"),
                make_pf(2, "left.py", "Python"),
                make_pf(3, "right.py", "Python"),
                make_pf(4, "main.py", "Python"),
            ],
            {
                1: "def base(v: int) -> int:\n    return v + 1\n",
                2: "from shared import base\ndef lfn(v: int) -> int:\n    return base(v)\n",
                3: "from shared import base\ndef rfn(v: int) -> int:\n    return base(v)\n",
                4: "from left import lfn\nfrom right import rfn\n_ = lfn(1) + rfn(2)\n",
            },
            [],
        ),
        (
            "p9_cf_ts_clean_barrel_neg",
            [
                make_pf(1, "src/impl.ts", "TypeScript"),
                make_pf(2, "src/index.ts", "TypeScript"),
                make_pf(3, "src/consumer.ts", "TypeScript"),
            ],
            {
                1: "export default function init(n: number): number { return n; }\nexport const mul = (a: number, b: number): number => a * b;\n",
                2: "export { default as init, mul } from './impl';\n",
                3: "import { init, mul } from './index';\nexport const out = init(2) + mul(3, 4);\n",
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
        "case_count": len(_PHASE9_SINGLE_CASES) + len(cross_cases),
        "excluded_cases": _EXCLUDED_UNSUPPORTED_CASES,
        "excluded_count": len(_EXCLUDED_UNSUPPORTED_CASES),
        "latency_ms": latency_ms,
        "overall": _compute_metrics_dict(overall["tp"], overall["fp"], overall["tn"], overall["fn"]),
        "by_language": {
            k: _compute_metrics_dict(c["tp"], c["fp"], c["tn"], c["fn"]) for k, c in sorted(by_lang.items())
        },
        "by_rule": {
            k: _compute_metrics_dict(c["tp"], c["fp"], 0, c["fn"]) for k, c in sorted(by_rule.items())
        },
    }


def test_phase9_realistic_benchmark_suite() -> None:
    r1 = run_phase9_benchmark()
    r2 = run_phase9_benchmark()
    assert r1["overall"] == r2["overall"]
    assert r1["by_rule"] == r2["by_rule"]
    assert r1["excluded_count"] == 3
    assert r1["overall"]["precision"] >= 0.95
    assert r1["overall"]["recall"] >= 0.95
