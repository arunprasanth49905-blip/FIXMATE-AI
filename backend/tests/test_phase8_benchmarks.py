"""Phase 8.1: Comprehensive rule-level & cross-file benchmark suite (3+ pos & neg per rule)."""

from collections import Counter, defaultdict
import time
from typing import Any

from app.models.project_file import ProjectFile
from app.services.project_graph_service import ProjectGraphService
from app.services.static_analysis_service import StaticAnalysisService
from tests.test_detection_benchmarks import _compute_metrics_dict

_P8_SINGLE_CASES: list[tuple[str, str, str, list[str]]] = [
    # --- PYTHON (18 single-file rules x 3 positive) ---
    ("p8_py001_1", "Python", "def bad(:\n    pass\n", ["PY001"]),
    ("p8_py001_2", "Python", "if True\n    x = 1\n", ["PY001"]),
    ("p8_py001_3", "Python", "vals = [1, 2\n", ["PY001"]),
    ("p8_py002_1", "Python", "try:\n    int('1')\nexcept:\n    raise\n", ["PY002"]),
    ("p8_py002_2", "Python", "def f():\n    try:\n        return 1\n    except:\n        return 0\n", ["PY002"]),
    ("p8_py002_3", "Python", "try:\n    x = 1\nexcept:\n    x = 2\n", ["PY002"]),
    ("p8_py002b_1", "Python", "try:\n    int('a')\nexcept ValueError:\n    pass\n", ["PY002B"]),
    ("p8_py002b_2", "Python", "try:\n    int('b')\nexcept TypeError:\n    pass\n", ["PY002B"]),
    ("p8_py002b_3", "Python", "def f():\n    try:\n        return 1\n    except Exception:\n        pass\n", ["PY002B"]),
    ("p8_py003_1", "Python", "eval('1+1')\n", ["PY003"]),
    ("p8_py003_2", "Python", "exec('x=1')\n", ["PY003"]),
    ("p8_py003_3", "Python", "def run(s):\n    return eval(s)\n", ["PY003"]),
    ("p8_py003b_1", "Python", "import pickle\npickle.loads(b'x')\n", ["PY003B"]),
    ("p8_py003b_2", "Python", "import pickle as pk\npk.loads(b'x')\n", ["PY003B"]),
    ("p8_py003b_3", "Python", "from pickle import loads\nloads(b'x')\n", ["PY003B"]),
    ("p8_py003c_1", "Python", "import subprocess\nsubprocess.run('ls', shell=True)\n", ["PY003C"]),
    ("p8_py003c_2", "Python", "import subprocess as sp\nsp.Popen('echo 1', shell=True)\n", ["PY003C"]),
    ("p8_py003c_3", "Python", "from subprocess import call\ncall('dir', shell=True)\n", ["PY003C"]),
    ("p8_py004_1", "Python", "def f(a=[]):\n    return a\n", ["PY004"]),
    ("p8_py004_2", "Python", "def g(b={}):\n    return b\n", ["PY004"]),
    ("p8_py004_3", "Python", "def h(s={1}):\n    return s\n", ["PY004"]),
    ("p8_py005_1", "Python", "def f(x):\n    return x == None\n", ["PY005"]),
    ("p8_py005_2", "Python", "def g(x):\n    return x != None\n", ["PY005"]),
    ("p8_py005_3", "Python", "def h(a):\n    return a == None\n", ["PY005"]),
    ("p8_py005b_1", "Python", "def f(x):\n    return x is 'abc'\n", ["PY005B"]),
    ("p8_py005b_2", "Python", "def g(n):\n    return n is 42\n", ["PY005B"]),
    ("p8_py005b_3", "Python", "def h(s):\n    return s is not 'ok'\n", ["PY005B"]),
    ("p8_py006_1", "Python", "import os\n", ["PY006"]),
    ("p8_py006_2", "Python", "import json as j\n", ["PY006"]),
    ("p8_py006_3", "Python", "from math import sqrt\n", ["PY006"]),
    ("p8_py007_1", "Python", "def f(a):\n    unused = 1\n    return a\n", ["PY007"]),
    ("p8_py007_2", "Python", "def g():\n    tmp = 42\n    return 0\n", ["PY007"]),
    ("p8_py007_3", "Python", "def h(x):\n    dead = x + 1\n    return x\n", ["PY007"]),
    ("p8_py008_1", "Python", "def f():\n    return open('a.txt')\n", ["PY008"]),
    ("p8_py008_2", "Python", "def g():\n    fh = open('b.txt')\n    return fh.read()\n", ["PY008"]),
    ("p8_py008_3", "Python", "def h():\n    fp = open('c.txt', 'w')\n    fp.write('hi')\n", ["PY008"]),
    ("p8_py009_1", "Python", "def f():\n    x = missing_name\n    return x\n", ["PY009"]),
    ("p8_py009_2", "Python", "def g():\n    return unknown_fn(1)\n", ["PY009"]),
    ("p8_py009_3", "Python", "def h():\n    return nope_var + 1\n", ["PY009"]),
    ("p8_py010_1", "Python", "d = {'a': 1, 'a': 2}\n", ["PY010"]),
    ("p8_py010_2", "Python", "cfg = {1: 'x', 1: 'y'}\n", ["PY010"]),
    ("p8_py010_3", "Python", "def m():\n    return {'k': 1, 'k': 2}\n", ["PY010"]),
    ("p8_py011_1", "Python", "def f():\n    return 1\n    return 2\n", ["PY011"]),
    ("p8_py011_2", "Python", "def g():\n    raise ValueError('x')\n    return 0\n", ["PY011"]),
    ("p8_py011_3", "Python", "def h(xs):\n    for x in xs:\n        break\n        _ = x\n", ["PY011"]),
    ("p8_py012_1", "Python", "def f():\n    try:\n        return 1\n    finally:\n        return 2\n", ["PY012"]),
    ("p8_py012_2", "Python", "def g(xs):\n    for x in xs:\n        try:\n            pass\n        finally:\n            break\n", ["PY012", "PY007"]),
    ("p8_py012_3", "Python", "def h(xs):\n    for x in xs:\n        try:\n            _ = x\n        finally:\n            continue\n", ["PY012"]),
    ("p8_py014_1", "Python", "def f():\n    y = x + 1\n    x = 2\n    return y + x\n", ["PY014"]),
    ("p8_py014_2", "Python", "def g(flag: bool):\n    if flag:\n        v = 1\n    return v\n", ["PY014"]),
    ("p8_py014_3", "Python", "def h():\n    k += 1\n    return k\n", ["PY014"]),
    ("p8_py015_1", "Python", "async def w():\n    return 1\nasync def r():\n    w()\n", ["PY015"]),
    ("p8_py015_2", "Python", "async def job():\n    return 2\nasync def run():\n    job()\n", ["PY015"]),
    ("p8_py015_3", "Python", "class C:\n    async def step(self):\n        return 1\n    async def go(self):\n        self.step()\n", ["PY015"]),
    # --- Python negative (10 clean non-bug variations) ---
    ("p8_py_neg_1", "Python", "def ok(items: list[int] | None = None) -> list[int]:\n    return items if items is not None else []\n", []),
    ("p8_py_neg_2", "Python", "def corr(flag: bool) -> int:\n    if flag:\n        x = 5\n    if flag:\n        return x\n    return 0\n", []),
    ("p8_py_neg_3", "Python", "async def task() -> int:\n    return 1\nasync def main() -> int:\n    return await task()\n", []),
    ("p8_py_neg_4", "Python", "with open('x.txt', encoding='utf-8') as f:\n    DATA = f.read()\n", []),
    ("p8_py_neg_5", "Python", "def safe_try(s: str) -> int:\n    try:\n        return int(s)\n    except ValueError as err:\n        raise RuntimeError('bad') from err\n", []),
    ("p8_py_neg_6", "Python", "def dict_ok(a: str, b: str) -> dict[str, int]:\n    return {a: 1, b: 2}\n", []),
    ("p8_py_neg_7", "Python", "def finally_ok() -> int:\n    x = 0\n    try:\n        x = 1\n    finally:\n        x += 1\n    return x\n", []),
    ("p8_py_neg_8", "Python", "def loop_used(xs: list[int]) -> int:\n    total = 0\n    for x in xs:\n        total += x\n    return total\n", []),
    ("p8_py_neg_9", "Python", "def identity_none(v: object) -> bool:\n    return v is None or v is not None\n", []),
    ("p8_py_neg_10", "Python", "import json\ndef parse_safe(raw: str) -> object:\n    return json.loads(raw)\n", []),

    # --- JAVASCRIPT (12 rules x 3 positive) ---
    ("p8_js001_1", "JavaScript", "function f( { return 1; }\n", ["JS001"]),
    ("p8_js001_2", "JavaScript", "const s = 'open;\n", ["JS001"]),
    ("p8_js001_3", "JavaScript", "const r = /unclosed;\n", ["JS001"]),
    ("p8_js002_1", "JavaScript", "eval('1+1');\n", ["JS002"]),
    ("p8_js002_2", "JavaScript", "const fn = new Function('return 1');\n", ["JS002"]),
    ("p8_js002_3", "JavaScript", "function g(s) { return eval(s); }\n", ["JS002"]),
    ("p8_js003_1", "JavaScript", "var a = 1;\n", ["JS003"]),
    ("p8_js003_2", "JavaScript", "function f() { var b = 2; return b; }\n", ["JS003"]),
    ("p8_js003_3", "JavaScript", "export function g() { var c = 3; return c; }\n", ["JS003"]),
    ("p8_js004_1", "JavaScript", "export const eq1 = (a, b) => a == b;\n", ["JS004"]),
    ("p8_js004_2", "JavaScript", "export const eq2 = (a, b) => a != b;\n", ["JS004"]),
    ("p8_js004_3", "JavaScript", "function cmp(x) { return x == 0; }\n", ["JS004"]),
    ("p8_js005_1", "JavaScript", "function f() { debugger; }\n", ["JS005"]),
    ("p8_js005_2", "JavaScript", "debugger;\n", ["JS005"]),
    ("p8_js005_3", "JavaScript", "const g = () => { debugger; };\n", ["JS005"]),
    ("p8_js006_1", "JavaScript", "try { work(); } catch (e) {}\n", ["JS006"]),
    ("p8_js006_2", "JavaScript", "try { a(); } catch (err) { }\n", ["JS006"]),
    ("p8_js006_3", "JavaScript", "function f() { try { x(); } catch (e) {} }\n", ["JS006"]),
    ("p8_js007_1", "JavaScript", "import unusedA from './a';\n", ["JS007"]),
    ("p8_js007_2", "JavaScript", "import { unusedB } from './b';\n", ["JS007"]),
    ("p8_js007_3", "JavaScript", "import { x as unusedC } from './c';\n", ["JS007"]),
    ("p8_js008_1", "JavaScript", "if (a = b) { work(); }\n", ["JS008"]),
    ("p8_js008_2", "JavaScript", "while (item = next()) { run(item); }\n", ["JS008"]),
    ("p8_js008_3", "JavaScript", "function f(x) { if (x = 1) { return x; } }\n", ["JS008"]),
    ("p8_js009_1", "JavaScript", "function f() {\n  return 1;\n  const a = 2;\n}\n", ["JS009"]),
    ("p8_js009_2", "JavaScript", "function g() {\n  return 1;\n  const x = 2;\n}\n", ["JS009"]),
    ("p8_js009_3", "JavaScript", "function h() {\n  throw new Error('x');\n  const y = 3;\n}\n", ["JS009"]),
    ("p8_js010_1", "JavaScript", "const a = 1;\na = 2;\n", ["JS010"]),
    ("p8_js010_2", "JavaScript", "function f() {\n  const x = 1;\n  x += 2;\n  return x;\n}\n", ["JS010"]),
    ("p8_js010_3", "JavaScript", "export const c = 3;\nc = 4;\n", ["JS010"]),
    ("p8_js011_1", "JavaScript", "const x = 1;\nconst x = 2;\n", ["JS011"]),
    ("p8_js011_2", "JavaScript", "function f() {\n  let y = 1;\n  let y = 2;\n  return y;\n}\n", ["JS011"]),
    ("p8_js011_3", "JavaScript", "const z = 1;\nlet z = 2;\n", ["JS011"]),
    ("p8_js012_1", "JavaScript", "return 1;\n", ["JS012"]),
    ("p8_js012_2", "JavaScript", "const a = 1;\nreturn a;\n", ["JS012"]),
    ("p8_js012_3", "JavaScript", "  return false;\n", ["JS012"]),
    # --- JavaScript negative (8 clean non-bug variations) ---
    ("p8_js_neg_1", "JavaScript", "export function ok(a, b) { return a === b; }\n", []),
    ("p8_js_neg_2", "JavaScript", "const x = 1;\nfunction f(x) {\n  x = 2;\n  return x;\n}\n", []),
    ("p8_js_neg_3", "JavaScript", "export const jsx = (s) => (<div>{s}</div>);\n", []),
    ("p8_js_neg_4", "JavaScript", "import { used } from './m';\nexport const out = used();\n", []),
    ("p8_js_neg_5", "JavaScript", "export function safeCatch() { try { return 1; } catch (e) { throw e; } }\n", []),
    ("p8_js_neg_6", "JavaScript", "export const cmpNull = (v) => v == null || v !== undefined;\n", []),
    ("p8_js_neg_7", "JavaScript", "const re = /const a = 1; a = 2;/;\nexport const s = 'return 1; debugger;';\n", []),
    ("p8_js_neg_8", "JavaScript", "function outer() { let a = 1; function inner() { a = 2; return a; } return inner(); }\n", []),

    # --- TYPESCRIPT (16 rules x 3 positive) ---
    ("p8_ts001_1", "TypeScript", "function f(: number { return 1; }\n", ["TS001"]),
    ("p8_ts001_2", "TypeScript", "const s: string = 'open;\n", ["TS001"]),
    ("p8_ts001_3", "TypeScript", "const t = `open;\n", ["TS001"]),
    ("p8_ts002_1", "TypeScript", "eval('1+1');\n", ["TS002"]),
    ("p8_ts002_2", "TypeScript", "const fn = new Function('return 1');\n", ["TS002"]),
    ("p8_ts002_3", "TypeScript", "export function g(s: string) { return eval(s); }\n", ["TS002"]),
    ("p8_ts003_1", "TypeScript", "var a: number = 1;\n", ["TS003"]),
    ("p8_ts003_2", "TypeScript", "export function f() { var b = 2; return b; }\n", ["TS003"]),
    ("p8_ts003_3", "TypeScript", "var c = true;\n", ["TS003"]),
    ("p8_ts004_1", "TypeScript", "export const eq1 = (a: number, b: number) => a == b;\n", ["TS004"]),
    ("p8_ts004_2", "TypeScript", "export const eq2 = (a: string, b: string) => a != b;\n", ["TS004"]),
    ("p8_ts004_3", "TypeScript", "export function cmp(x: number) { return x == 0; }\n", ["TS004"]),
    ("p8_ts005_1", "TypeScript", "debugger;\n", ["TS005"]),
    ("p8_ts005_2", "TypeScript", "export function f() { debugger; }\n", ["TS005"]),
    ("p8_ts005_3", "TypeScript", "export const g = () => { debugger; };\n", ["TS005"]),
    ("p8_ts006_1", "TypeScript", "try { work(); } catch (e) {}\n", ["TS006"]),
    ("p8_ts006_2", "TypeScript", "try { a(); } catch (err: unknown) { }\n", ["TS006"]),
    ("p8_ts006_3", "TypeScript", "export function f() { try { x(); } catch (e) {} }\n", ["TS006"]),
    ("p8_ts007_1", "TypeScript", "import unusedA from './a';\n", ["TS007"]),
    ("p8_ts007_2", "TypeScript", "import { unusedB } from './b';\n", ["TS007"]),
    ("p8_ts007_3", "TypeScript", "import { x as unusedC } from './c';\n", ["TS007"]),
    ("p8_ts008_1", "TypeScript", "if (a = b) { work(); }\n", ["TS008"]),
    ("p8_ts008_2", "TypeScript", "while (item = next()) { run(item); }\n", ["TS008"]),
    ("p8_ts008_3", "TypeScript", "export function f(x: number) { if (x = 1) { return x; } }\n", ["TS008"]),
    ("p8_ts009_1", "TypeScript", "export function f(): number {\n  return 1;\n  const a = 2;\n}\n", ["TS009"]),
    ("p8_ts009_2", "TypeScript", "export function g(): number {\n  return 1;\n  const x = 2;\n}\n", ["TS009"]),
    ("p8_ts009_3", "TypeScript", "export function h(): void {\n  throw new Error('x');\n  const y = 3;\n}\n", ["TS009"]),
    ("p8_ts010_1", "TypeScript", "const a = 1;\na = 2;\n", ["TS010"]),
    ("p8_ts010_2", "TypeScript", "function f() {\n  const x = 1;\n  x += 2;\n  return x;\n}\n", ["TS010"]),
    ("p8_ts010_3", "TypeScript", "export const c = 3;\nc = 4;\n", ["TS010"]),
    ("p8_ts011_1", "TypeScript", "const x = 1;\nconst x = 2;\n", ["TS011"]),
    ("p8_ts011_2", "TypeScript", "function f() {\n  let y = 1;\n  let y = 2;\n  return y;\n}\n", ["TS011"]),
    ("p8_ts011_3", "TypeScript", "const z = 1;\nlet z = 2;\n", ["TS011"]),
    ("p8_ts012_1", "TypeScript", "return 1;\n", ["TS012"]),
    ("p8_ts012_2", "TypeScript", "const a = 1;\nreturn a;\n", ["TS012"]),
    ("p8_ts012_3", "TypeScript", "  return false;\n", ["TS012"]),
    ("p8_ts101_1", "TypeScript", "// @ts-ignore\nexport const a = 1;\n", ["TS101"]),
    ("p8_ts101_2", "TypeScript", "// @ts-nocheck\nexport const b = 2;\n", ["TS101"]),
    ("p8_ts101_3", "TypeScript", "/* @ts-ignore */\nexport const c = 3;\n", ["TS101"]),
    ("p8_ts102_1", "TypeScript", "export function f(x: any): number { return 1; }\n", ["TS102"]),
    ("p8_ts102_2", "TypeScript", "export const v = (1 as any);\n", ["TS102"]),
    ("p8_ts102_3", "TypeScript", "export function g(): any { return null; }\n", ["TS102"]),
    ("p8_ts103_1", "TypeScript", "export function f(x?: { a: number }) { return x!.a; }\n", ["TS103"]),
    ("p8_ts103_2", "TypeScript", "export const len = (s?: string) => s!.length;\n", ["TS103"]),
    ("p8_ts103_3", "TypeScript", "export function g(arr?: number[]) { return arr!.pop(); }\n", ["TS103"]),
    ("p8_ts104_1", "TypeScript", "import type { U } from './u';\nexport const x = new U();\n", ["TS104"]),
    ("p8_ts104_2", "TypeScript", "import { type R } from './r';\nexport const ok = (o: unknown) => o instanceof R;\n", ["TS104"]),
    ("p8_ts104_3", "TypeScript", "import type Mk from './m';\nexport const v = Mk();\n", ["TS104"]),
    # --- TypeScript negative (8 clean non-bug variations) ---
    ("p8_ts_neg_1", "TypeScript", "export interface Cfg { id: number }\nexport const run = (c: Cfg): number => c.id;\n", []),
    ("p8_ts_neg_2", "TypeScript", "export function fmt(x: string): string;\nexport function fmt(x: number): string;\nexport function fmt(x: string | number): string { return String(x); }\n", []),
    ("p8_ts_neg_3", "TypeScript", "import type { U } from './u';\nexport const fn = (u: U): string => String(u);\n", []),
    ("p8_ts_neg_4", "TypeScript", "export const Widget = ({ s }: { s: string }) => (<span>{s}</span>);\n", []),
    ("p8_ts_neg_5", "TypeScript", "import type * as Models from './models';\nexport const idOf = (u: Models.User): number => u.id;\n", []),
    ("p8_ts_neg_6", "TypeScript", "export function safeOpt(u?: { name: string }): string { return u?.name ?? 'anon'; }\n", []),
    ("p8_ts_neg_7", "TypeScript", "export const strictEq = (a: number, b: number): boolean => a === b;\n", []),
    ("p8_ts_neg_8", "TypeScript", "export function blockShadow(x: number): number { if (x > 0) { const y = x; return y; } const y = 0; return y; }\n", []),
]


def run_phase8_benchmark() -> dict[str, Any]:
    """Run comprehensive Phase 8 benchmark (3+ positive & negative examples for every rule)."""
    static_svc = StaticAnalysisService()
    graph_svc = ProjectGraphService()

    overall = Counter(tp=0, fp=0, tn=0, fn=0)
    by_lang: dict[str, Counter[str]] = defaultdict(Counter)
    by_rule: dict[str, Counter[str]] = defaultdict(Counter)
    t_start = time.perf_counter()

    for _cid, lang, src, exp_rules in _P8_SINGLE_CASES:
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
        return ProjectFile(id=fid, project_id=1, relative_path=path, language=lang, size_bytes=100, status="active")

    # Cross-file: 3+ positive per rule (GRAPH001-004, PY013, SEM001) + 3 clean negative projects
    cross_cases: list[tuple[str, list[ProjectFile], dict[int, str], list[str]]] = [
        ("cf_g1_1", [make_pf(1, "a.py", "Python")], {1: "from .missing import x\n_ = x\n"}, ["GRAPH001"]),
        ("cf_g1_2", [make_pf(1, "a.ts", "TypeScript")], {1: "import { x } from './missing';\nexport const y = x;\n"}, ["GRAPH001"]),
        ("cf_g1_3", [make_pf(1, "a.js", "JavaScript")], {1: "import { x } from './nope';\nexport const y = x;\n"}, ["GRAPH001"]),
        ("cf_g2_1", [make_pf(1, "a.py", "Python"), make_pf(2, "b.py", "Python")], {1: "from b import fb\ndef fa(): return fb()\n", 2: "from a import fa\ndef fb(): return fa()\n"}, ["GRAPH002"]),
        ("cf_g2_2", [make_pf(1, "a.ts", "TypeScript"), make_pf(2, "b.ts", "TypeScript")], {1: "import { fb } from './b';\nexport function fa() { return fb(); }\n", 2: "import { fa } from './a';\nexport function fb() { return fa(); }\n"}, ["GRAPH002"]),
        ("cf_g2_3", [make_pf(1, "a.js", "JavaScript"), make_pf(2, "b.js", "JavaScript")], {1: "import { fb } from './b';\nexport function fa() { return fb(); }\n", 2: "import { fa } from './a';\nexport function fb() { return fa(); }\n"}, ["GRAPH002"]),
        ("cf_g3_1", [make_pf(1, "u.py", "Python"), make_pf(2, "c.py", "Python")], {1: "def ok(): return 1\n", 2: "from u import ok, nope\n_ = (ok, nope)\n"}, ["GRAPH003"]),
        ("cf_g3_2", [make_pf(1, "u.ts", "TypeScript"), make_pf(2, "c.ts", "TypeScript")], {1: "export function ok(): number { return 1; }\n", 2: "import { ok, nope } from './u';\nexport const x = ok() + (nope ? 1 : 0);\n"}, ["GRAPH003"]),
        ("cf_g3_3", [make_pf(1, "u.js", "JavaScript"), make_pf(2, "c.js", "JavaScript")], {1: "export function ok() { return 1; }\n", 2: "import { ok, nope } from './u';\nexport const x = ok() + (nope ? 1 : 0);\n"}, ["GRAPH003"]),
        ("cf_g4_1", [make_pf(1, "u.py", "Python"), make_pf(2, "c.py", "Python")], {1: "def used(): return 1\ndef unused(): return 2\n", 2: "from u import used\n_ = used()\n"}, ["GRAPH004"]),
        ("cf_g4_2", [make_pf(1, "u.ts", "TypeScript"), make_pf(2, "c.ts", "TypeScript")], {1: "export function used(): number { return 1; }\nexport const unused = 2;\n", 2: "import { used } from './u';\nexport const x = used();\n"}, ["GRAPH004"]),
        ("cf_g4_3", [make_pf(1, "u.js", "JavaScript"), make_pf(2, "c.js", "JavaScript")], {1: "export function used() { return 1; }\nexport const unused = 2;\n", 2: "import { used } from './u';\nexport const x = used();\n"}, ["GRAPH004"]),
        ("cf_py013_1", [make_pf(1, "u.py", "Python"), make_pf(2, "c.py", "Python")], {1: "def add(a: int, b: int) -> int:\n    return a + b\n", 2: "from u import add\n_ = add(1)\n"}, ["PY013"]),
        ("cf_py013_2", [make_pf(1, "u.py", "Python"), make_pf(2, "c.py", "Python")], {1: "class Svc:\n    @staticmethod\n    def go(x: int) -> int:\n        return x\n", 2: "from u import Svc\n_ = Svc.go()\n"}, ["PY013"]),
        ("cf_py013_3", [make_pf(1, "u.py", "Python")], {1: "class W:\n    def step(self, a: int, b: int) -> int:\n        return a + b\n    def run(self) -> int:\n        return self.step(1)\n"}, ["PY013"]),
        ("cf_sem001_1", [make_pf(1, "u.ts", "TypeScript"), make_pf(2, "c.ts", "TypeScript")], {1: "export function add(a: number, b: number): number { return a + b; }\n", 2: "import { add } from './u';\nexport const x = add(1);\n"}, ["SEM001"]),
        ("cf_sem001_2", [make_pf(1, "u.ts", "TypeScript"), make_pf(2, "c.ts", "TypeScript")], {1: "export const mul = (a: number, b: number): number => a * b;\n", 2: "import { mul } from './u';\nexport const x = mul(1, 2, 3);\n"}, ["SEM001"]),
        ("cf_sem001_3", [make_pf(1, "u.js", "JavaScript"), make_pf(2, "c.js", "JavaScript")], {1: "export function sub(a, b) { return a - b; }\n", 2: "import { sub } from './u';\nexport const x = sub(1);\n"}, ["SEM001"]),
        ("cf_neg_1", [make_pf(1, "pkg/__init__.py", "Python"), make_pf(2, "pkg/impl.py", "Python"), make_pf(3, "main.py", "Python")], {1: "from .impl import calc\n", 2: "def calc(a: int, b: int = 0) -> int:\n    return a + b\n", 3: "from pkg import calc\n_ = calc(1)\n"}, []),
        ("cf_neg_2", [make_pf(1, "u.ts", "TypeScript"), make_pf(2, "c.ts", "TypeScript")], {1: "export default function defFn(a: number): number { return a; }\nexport const sq = (x: number): number => x * x;\n", 2: "import defFn, { sq } from './u';\nexport const out = defFn(1) + sq(2);\n"}, []),
        ("cf_neg_3", [make_pf(1, "u.js", "JavaScript"), make_pf(2, "c.js", "JavaScript")], {1: "export function flex(a, ...rest) { return a + rest.length; }\n", 2: "import { flex } from './u';\nexport const out = flex(1, 2, 3);\n"}, []),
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
        "case_count": len(_P8_SINGLE_CASES) + len(cross_cases),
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


def test_phase8_comprehensive_benchmark_coverage_and_accuracy() -> None:
    r1 = run_phase8_benchmark()
    r2 = run_phase8_benchmark()
    assert r1["overall"] == r2["overall"]
    assert r1["by_rule"] == r2["by_rule"]
    assert r1["excluded_count"] == 0
    assert r1["overall"]["precision"] >= 0.98
    assert r1["overall"]["recall"] >= 0.98
    # Every single rule in the catalog has >= 3 true positives in the Phase 8 benchmark
    for rid, stats in r1["by_rule"].items():
        assert stats["tp"] >= 3, f"{rid} had fewer than 3 TPs: {stats}"
