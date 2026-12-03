"""Phase 5 reliability tests: Python scope, JS/TS lexer, ProjectGraph, Gemini batching, and perf."""

import json
from pathlib import Path
import time
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.services.gemini_analysis_service import GeminiAnalysisService
from app.services.static_analysis_service import StaticAnalysisService


def test_python_scope_aliases_and_new_rules() -> None:
    svc = StaticAnalysisService()

    # Clean complex scope: nested closure, nonlocal, global, AugAssign, AsyncWith, ExitStack, string annotations
    clean_src = """from __future__ import annotations
from contextlib import ExitStack
import typing

__all__ = ['MyBox']
COUNTER = 0

class MyBox:
    def method(self, x: 'typing.Optional[int]') -> int:
        acc = x or 0
        def add_one() -> int:
            nonlocal acc
            global COUNTER
            acc += 1
            COUNTER += 1
            return acc
        return add_one()

async def async_read(path: str) -> str:
    async with open(path, encoding='utf-8') as f:
        return f.read()

def multi_open(p1: str) -> str:
    with ExitStack() as st:
        f = st.enter_context(open(p1, encoding='utf-8'))
        return f.read()
"""
    findings, parse_failed = svc.analyze_file("Python", clean_src)
    assert parse_failed is False
    assert findings == []

    # Aliased unsafe calls + undefined variable + dup dict key + unreachable + finally return
    buggy_src = """import pickle as pk
from subprocess import Popen

def danger(raw: bytes) -> int:
    pk.loads(raw)
    Popen('ls', shell=True)
    d = {'k': 1, 'k': 2}
    try:
        return missing_symbol + d['k']
        never_runs = 1
    finally:
        return 0
"""
    bug_findings, bug_err = svc.analyze_file("Python", buggy_src)
    assert bug_err is False
    rule_ids = {f.rule_id for f in bug_findings}
    assert {"PY003B", "PY003C", "PY009", "PY010", "PY011", "PY012"}.issubset(rule_ids)


def test_js_and_ts_lexical_isolation_and_new_rules() -> None:
    svc = StaticAnalysisService()

    # Template interpolation + regex literals + comments + strings -> zero false positives
    clean_js = r"""// var old = 1; if (a == b) {} eval('x');
export function build(name) {
  const re = /['"`(\[]/;
  const msg = `Hello ${name ? name.trim() : 'guest'} == "var"`;
  return re.test(msg) ? msg : '';
}
"""
    js_findings, js_err = svc.analyze_file("JavaScript", clean_js)
    assert js_err is False
    assert js_findings == []

    # Assignment in condition + unreachable after throw
    bad_js = """export function check(a) {
  if (a = 5) {
    throw new Error('bad');
    const after = 1;
  }
  return a;
}
"""
    bad_js_findings, bad_js_err = svc.analyze_file("JavaScript", bad_js)
    assert bad_js_err is False
    assert {f.rule_id for f in bad_js_findings} >= {"JS008", "JS009"}

    # TypeScript: string literal containing ': any', '!.prop', '@ts-ignore' must NOT trigger
    clean_ts = """// Ordinary comment
export const text = "x: any; obj!.val; // @ts-ignore";
"""
    ts_findings, ts_err = svc.analyze_file("TypeScript", clean_ts)
    assert ts_err is False
    assert ts_findings == []


def test_project_graph_cross_file_and_selected_scope_isolation(
    client: TestClient, workspace_dir: Path
) -> None:
    proj_dir = workspace_dir / "graph_proj"
    proj_dir.mkdir()
    (proj_dir / "a.py").write_text("from .b import val\nfrom .missing_mod import nope\n", encoding="utf-8")
    (proj_dir / "b.py").write_text("from .a import something\nimport json\nval = json.dumps({})\n", encoding="utf-8")
    (proj_dir / "index.ts").write_text("import React from 'react';\nimport { x } from './missing';\nexport const y = React ? x : null;\n", encoding="utf-8")

    proj = client.post(
        "/api/v1/projects",
        json={"name": "graph-proj", "root_path": str(proj_dir)},
    ).json()
    pid = proj["id"]
    client.post(f"/api/v1/projects/{pid}/scan-files")
    files = {f["relative_path"]: f for f in client.get(f"/api/v1/projects/{pid}/files").json()}

    # 1. Selected-file analysis on index.ts -> only index.ts GRAPH001, no external 'react' FP, no a.py/b.py findings
    sel_run = client.post(
        f"/api/v1/projects/{pid}/analyze",
        json={"use_gemini": False, "file_ids": [files["index.ts"]["id"]]},
    ).json()
    sel_findings = client.get(f"/api/v1/analyses/{sel_run['id']}/findings").json()
    assert all(f["relative_path"] == "index.ts" for f in sel_findings)
    assert any(f["rule_id"] == "GRAPH001" for f in sel_findings)
    assert not any("react" in f["title"].lower() for f in sel_findings)

    # 2. Full-project analysis -> detects GRAPH001 (missing_mod, ./missing) AND GRAPH002 (a.py <-> b.py cycle)
    full_run = client.post(f"/api/v1/projects/{pid}/analyze", json={"use_gemini": False}).json()
    full_findings = client.get(f"/api/v1/analyses/{full_run['id']}/findings").json()
    rule_ids = {f["rule_id"] for f in full_findings}
    assert "GRAPH001" in rule_ids
    assert "GRAPH002" in rule_ids


@pytest.mark.asyncio
async def test_gemini_batching_oversized_omission_and_partial_failure(tmp_path: Path) -> None:
    settings = Settings(
        app_env="test",
        database_url=f"sqlite:///{(tmp_path / 'b.db').as_posix()}",
        gemini_api_key="AIzaFakeBatchingTestKey1234567890",
        gemini_model="gemini-2.5-flash",
        gemini_max_prompt_chars=1200,
    )
    svc = GeminiAnalysisService(settings)

    f1 = ("a.py", "Python", "print(1)\n" * 10)
    f2 = ("b.py", "Python", "print(2)\n" * 10)
    f_huge = ("huge.py", "Python", "x = 1\n" * 400)

    batches, omitted = svc._build_prompt_batches([f1, f2, f_huge])
    assert len(batches) >= 1
    assert omitted == ["huge.py"]

    # Multi-batch: 2 batches where batch 1 succeeds and batch 2 fails -> partial status preserves batch 1
    responses = [
        json.dumps([
            {
                "relative_path": "a.py",
                "title": "Batch 1 finding",
                "description": "Valid AI finding",
                "severity": "medium",
                "line_start": 1,
                "confidence": 0.8,
            }
        ]),
        RuntimeError("429 RESOURCE_EXHAUSTED"),
    ]

    def fake_sync(_prompt: str) -> str:
        item = responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    # Force 2 separate batches by adjusting prompt chars slightly or using 2 files that split
    settings2 = Settings(
        app_env="test",
        database_url=f"sqlite:///{(tmp_path / 'b2.db').as_posix()}",
        gemini_api_key="AIzaFakeBatchingTestKey1234567890",
        gemini_model="gemini-2.5-flash",
        gemini_max_prompt_chars=1000,
    )
    svc2 = GeminiAnalysisService(settings2)
    f_a = ("a.py", "Python", "x = 1\n" * 40)
    f_b = ("b.py", "Python", "y = 2\n" * 40)
    b2, om2 = svc2._build_prompt_batches([f_a, f_b, f_huge])
    assert len(b2) == 2
    assert om2 == ["huge.py"]

    with patch.object(svc2, "_call_gemini_sync", side_effect=fake_sync):
        res, status, err = await svc2.analyze_files([f_a, f_b, f_huge])

    assert status == "partial"
    assert "a.py" in res
    assert len(res["a.py"]) == 1
    assert "huge.py" in (err or "")
    assert "quota" in (err or "").lower()


def test_static_analysis_scalability_within_limits() -> None:
    svc = StaticAnalysisService()
    py_sample = "def f(x=[]):\n    return x\n" * 10
    js_sample = "const a = 1; if (a === 1) { console.log(a); }\n" * 10
    ts_sample = "export function g(x: unknown): string { return String(x); }\n" * 10

    start = time.perf_counter()
    for _ in range(34):
        svc.analyze_file("Python", py_sample)
        svc.analyze_file("JavaScript", js_sample)
        svc.analyze_file("TypeScript", ts_sample)
    elapsed = time.perf_counter() - start
    # 102 files analyzed deterministically well under 5 seconds
    assert elapsed < 5.0


def test_jsx_tsx_closing_tags_regex_and_division_regression() -> None:
    svc = StaticAnalysisService()

    # Simple JSX closing tag
    f1, e1 = svc.analyze_file("JavaScript", "export function App() { return (<div>hello</div>); }\n")
    assert e1 is False
    assert f1 == []

    # Multiple nested JSX elements
    nested_jsx = """export function Card({ title, body }) {
  return (
    <section className="card">
      <header><h2>{title}</h2></header>
      <div><p>{body}</p></div>
    </section>
  );
}
"""
    f2, e2 = svc.analyze_file("JavaScript", nested_jsx)
    assert e2 is False
    assert f2 == []

    # TSX with nested elements, expressions, division, and genuine regex containing delimiters
    tsx_code = r"""export function Ratio({ total, count }: { total: number; count: number }) {
  const half = (total + 2) / count;
  const re = /['"`(\[]/;
  return (
    <div>
      <span>{re.test(String(half)) ? 'ok' : 'no'}</span>
      <>fragment</>
    </div>
  );
}
"""
    f3, e3 = svc.analyze_file("TypeScript", tsx_code)
    assert e3 is False
    assert f3 == []

    # Existing JS/TS syntax error reporting still works
    bad_js, bad_e = svc.analyze_file("JavaScript", "const x = (/unterminated;\n")
    assert bad_e is True
    assert bad_js[0].rule_id == "JS001"


def test_python_match_case_pattern_bindings_and_none_names() -> None:
    import ast
    from app.services.python_analysis_service import _PythonASTVisitor

    svc = StaticAnalysisService()

    # case a:, case [a, *rest]:, case {"key": value, **remaining}:, nested class/sequence patterns
    match_src = """class Point:
    __match_args__ = ('x', 'y')
    def __init__(self, x: int, y: int) -> None:
        self.x = x
        self.y = y

def handle(val: object) -> object:
    match val:
        case Point(x, y):
            return x + y
        case [first, *rest]:
            return (first, len(rest))
        case {"key": value, **remaining}:
            return (value, len(remaining))
        case a:
            return a
"""
    findings, parse_failed = svc.analyze_file("Python", match_src)
    assert parse_failed is False
    assert findings == []

    # Genuinely undefined name inside match/case function still produces PY009
    undef_src = """def handle_bad(val: object) -> object:
    match val:
        case MissingCls(x):
            return x + truly_missing
        case _:
            return 0
"""
    u_findings, u_err = svc.analyze_file("Python", undef_src)
    assert u_err is False
    py009_titles = {f.title for f in u_findings if f.rule_id == "PY009"}
    assert "Undefined variable 'MissingCls'" in py009_titles
    assert "Undefined variable 'truly_missing'" in py009_titles

    # Direct AST visit with optional binding names set to None (e.g. wildcard / anonymous star)
    tree = ast.parse("def f():\n    pass\n")
    visitor = _PythonASTVisitor(tree)
    visitor.visit_MatchAs(ast.MatchAs(pattern=None, name=None))
    visitor.visit_MatchStar(ast.MatchStar(name=None))
    visitor.visit_MatchMapping(ast.MatchMapping(keys=[], patterns=[], rest=None))
