"""Phase 15.8, 15.9 & 15.10: Runtime-aware analysis benchmarks, performance scaling, and repair compatibility."""

from collections import Counter, defaultdict
import json
from pathlib import Path
import statistics
import time
import tracemalloc
from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient
from tests.conftest import TEST_ADMIN_PASSWORD, login_test_client

from app.core.config import Settings
from app.main import create_app
from app.models.project_file import ProjectFile
from app.services.gemini_repair_service import GeminiRepairService
from app.services.project_graph_service import ProjectGraphService
from app.services.symbol_index_service import ModuleIndex, SymbolIndexService
from tests.test_detection_benchmarks import _compute_metrics_dict


def _pf(fid: int, path: str, lang: str, size_bytes: int = 256) -> ProjectFile:
    return ProjectFile(
        id=fid,
        project_id=1,
        relative_path=path,
        language=lang,
        size_bytes=size_bytes,
        status="active",
    )


_EXCLUDED_CASES: list[dict[str, str]] = [
    {
        "id": "excl_p15_dynamic_import_eval",
        "category": "CrossFile",
        "reason": "Dynamic importlib/eval constructs cannot be resolved statically without executing code.",
    },
    {
        "id": "excl_p15_external_di_container",
        "category": "Framework",
        "reason": "Third-party runtime DI container registrations outside project source are out of scope.",
    },
    {
        "id": "excl_p15_runtime_thread_scheduler",
        "category": "Concurrency",
        "reason": "Non-deterministic OS/event-loop thread scheduling order cannot be proven statically.",
    },
]


def _build_benchmark_cases() -> list[tuple[str, str, list[ProjectFile], dict[int, str], list[str]]]:
    return [
        # 1. Python runtime positive (PY017-PY024)
        (
            "p15_py_runtime_pos",
            "PythonRuntime",
            [_pf(1, "app/flow.py", "Python")],
            {
                1: (
                    "async def bg():\n    return 1\n"
                    "def uninit(flag: bool):\n    if flag:\n        v = 1\n    return v\n"
                    "def miss_ret(x: int):\n    if x > 0:\n        return x\n"
                    "def dead(x: int):\n    return x\n    y = 2\n"
                    "def swallow():\n    try:\n        1 / 0\n    except ZeroDivisionError:\n        pass\n"
                    "def leak():\n    f = open('a.txt', 'r')\n    return f.read()\n"
                    "def mut_def(xs=[]):\n    xs.append(1)\n    return xs\n"
                    "def unawaited():\n    bg()\n"
                    "def dead_br():\n    ok = False\n    if ok:\n        return 1\n    return 0\n"
                )
            },
            ["PY017", "PY018", "PY019", "PY020", "PY021", "PY022", "PY023", "PY024"],
        ),
        # 2. Python runtime negative
        (
            "p15_py_runtime_neg",
            "PythonRuntime",
            [_pf(1, "app/clean.py", "Python")],
            {
                1: (
                    "from pydantic import BaseModel\n"
                    "class Safe(BaseModel):\n    tags: list[str] = []\n"
                    "async def bg():\n    return 1\n"
                    "def good(flag: bool) -> int:\n    v = 1 if flag else 2\n    return v\n"
                    "def safe_file():\n    with open('a.txt', 'r') as f:\n        return f.read()\n"
                    "async def caller():\n    return await bg()\n"
                )
            },
            [],
        ),
        # 3. TypeScript & JavaScript runtime positive
        (
            "p15_ts_runtime_pos",
            "JSTSRuntime",
            [_pf(1, "src/ts_bad.ts", "TypeScript"), _pf(2, "src/js_bad.js", "JavaScript")],
            {
                1: (
                    "async function save() { return 1; }\n"
                    "function tdz() {\n  console.log(x);\n  const x = 1;\n  return x;\n}\n"
                    "function noRet(n: number): number { if (n > 0) { return n; } }\n"
                    "function unreach(n: number) { return n;\n  const k = 2; }\n"
                    "function dropP() { save(); }\n"
                    "function deadIf() { const ok = false;\n  if (ok) { return 1; }\n  const p = null;\n  return p.val; }\n"
                    "function varLoop() { for (var i = 0; i < 2; i++) {\n  setTimeout(() => console.log(i), 5); } }\n"
                    "window.addEventListener('resize', () => {});\n"
                ),
                2: (
                    "async function saveJs() { return 1; }\n"
                    "function tdzJs() {\n  console.log(x);\n  const x = 1;\n  return x;\n}\n"
                    "function noRetJs(n) { if (n > 0) { return n; } }\n"
                    "function unreachJs(n) { return n;\n  const k = 2; }\n"
                    "function dropPJs() { saveJs(); }\n"
                    "function deadIfJs() { const ok = false;\n  if (ok) { return 1; }\n  const p = null;\n  return p.val; }\n"
                    "function varLoopJs() { for (var i = 0; i < 2; i++) {\n  setTimeout(() => console.log(i), 5); } }\n"
                    "window.addEventListener('resize', () => {});\n"
                ),
            },
            [
                "TS-W019", "TS-W020", "TS-W021", "TS-W022", "TS-W023", "TS-W024", "TS-W025", "TS-W026",
                "JS-W019", "JS-W020", "JS-W021", "JS-W022", "JS-W023", "JS-W024", "JS-W025", "JS-W026",
            ],
        ),
        # 4. TS/JS negative
        (
            "p15_ts_runtime_neg",
            "JSTSRuntime",
            [_pf(1, "src/clean.ts", "TypeScript")],
            {
                1: (
                    "function safe(msg: string): void { if (!msg) return; console.log(msg); }\n"
                    "const fn = () => {}; window.addEventListener('resize', fn); window.removeEventListener('resize', fn);\n"
                )
            },
            [],
        ),
        # 5. Async & Resource positive
        (
            "p15_async_res_pos",
            "AsyncResource",
            [_pf(1, "app/async_res.py", "Python"), _pf(2, "src/async_res.ts", "TypeScript")],
            {
                1: (
                    "import asyncio, tempfile, threading, time\n"
                    "async def job(): return 1\n"
                    "async def bad(st):\n"
                    "    asyncio.create_task(job())\n"
                    "    time.sleep(0.1)\n"
                    "    try:\n        await job()\n"
                    "    except Exception:\n        err = True\n        pass\n"
                    "    if not st.ready:\n        await job()\n        st.ready = True\n"
                    "def locks():\n    lk = threading.Lock()\n    lk.acquire()\n    d = tempfile.mkdtemp()\n"
                    "def dclose():\n    f = open('a.txt', 'r')\n    f.close()\n    f.close()\n"
                ),
                2: (
                    "function p() { return fetch('/x').then(r => r.json()); }\n"
                    "function ac() { const c = new AbortController(); return c.signal; }\n"
                ),
            },
            ["ASYNC001", "ASYNC002", "ASYNC003", "ASYNC004", "ASYNC005", "RES001", "RES002", "RES003", "RES004"],
        ),
        # 6. Async & Resource negative
        (
            "p15_async_res_neg",
            "AsyncResource",
            [_pf(1, "app/async_ok.py", "Python"), _pf(2, "src/async_ok.ts", "TypeScript")],
            {
                1: (
                    "import asyncio, tempfile, threading\n"
                    "async def job(): await asyncio.sleep(0.01); return 1\n"
                    "async def ok():\n    t = asyncio.create_task(job())\n    try:\n        return await t\n    except asyncio.CancelledError:\n        raise\n"
                    "def safe_res():\n    lk = threading.Lock()\n    with lk:\n        with tempfile.TemporaryDirectory() as d:\n            return d\n"
                ),
                2: (
                    "function p() { return fetch('/x').then(r => r.json()).catch(() => null); }\n"
                    "function ac() { const c = new AbortController(); c.abort(); return c.signal; }\n"
                ),
            },
            [],
        ),
        # 7. Framework Runtime positive
        (
            "p15_fw_runtime_pos",
            "FrameworkRuntime",
            [_pf(1, "app/fw.py", "Python"), _pf(2, "src/Comp.tsx", "TypeScript")],
            {
                1: (
                    "from fastapi import Depends\nfrom flask import Flask, g\nfrom django.db import transaction\nfrom sqlalchemy.ext.asyncio import AsyncSession\n"
                    "def dep():\n    f = open('x.txt', 'r')\n    yield f\n"
                    "app = Flask(__name__)\n@app.teardown_appcontext\ndef td(e):\n    db = g.get('db')\n"
                    "def dj():\n    with transaction.atomic():\n        try:\n            pass\n        except Exception:\n            x = 1\n"
                    "async def sq(m):\n    with AsyncSession(m) as s:\n        return s\n"
                ),
                2: (
                    "import { useEffect, useState } from 'react';\n"
                    "export function C() {\n"
                    "  const [v, setV] = useState(0);\n"
                    "  useEffect(() => { window.addEventListener('click', () => {}); }, []);\n"
                    "  useEffect(async () => { await Promise.resolve(); setV(1); }, []);\n"
                    "  return v;\n"
                    "}\n"
                ),
            },
            ["FWRT001", "FWRT002", "FWRT003", "FWRT004", "FWRT005", "FWRT006"],
        ),
        # 8. Framework Runtime negative
        (
            "p15_fw_runtime_neg",
            "FrameworkRuntime",
            [_pf(1, "app/fw_ok.py", "Python"), _pf(2, "src/CompOk.tsx", "TypeScript")],
            {
                1: (
                    "from fastapi import Depends\nfrom flask import Flask, g\nfrom django.db import transaction\nfrom sqlalchemy.ext.asyncio import AsyncSession\n"
                    "def dep():\n    f = open('x.txt', 'r')\n    try:\n        yield f\n    finally:\n        f.close()\n"
                    "app = Flask(__name__)\n@app.teardown_appcontext\ndef td(e):\n    db = g.pop('db', None)\n    if db is not None:\n        db.close()\n"
                    "def dj():\n    with transaction.atomic():\n        pass\n"
                    "async def sq(m):\n    async with AsyncSession(m) as s:\n        return s\n"
                ),
                2: (
                    "import { useEffect, useState } from 'react';\n"
                    "export function C() {\n"
                    "  const [v, setV] = useState(0);\n"
                    "  useEffect(() => { const h = () => {}; window.addEventListener('click', h); return () => window.removeEventListener('click', h); }, []);\n"
                    "  useEffect(async () => { let active = true; await Promise.resolve(); if (active) setV(1); }, []);\n"
                    "  return v;\n"
                    "}\n"
                ),
            },
            [],
        ),
        # 9. Cross-file Runtime positive
        (
            "p15_xrt_pos",
            "CrossFile",
            [_pf(1, "app/h.py", "Python"), _pf(2, "app/c.py", "Python")],
            {
                1: "cache = []\nasync def job(): return 1\ndef find(i): return None if i < 0 else 'a'\ndef mk(): return open('a.txt', 'r')\n",
                2: "from app.h import job, find, mk, cache\nasync def run():\n    job()\n    cache.append(1)\n    u = find(1).upper()\n    fh = mk()\n    return u\n",
            },
            ["XRT001", "XRT002", "XRT003", "XRT004"],
        ),
        # 10. Cross-file Runtime negative
        (
            "p15_xrt_neg",
            "CrossFile",
            [_pf(1, "app/h_ok.py", "Python"), _pf(2, "app/c_ok.py", "Python")],
            {
                1: "async def job(): return 1\ndef find(i): return None if i < 0 else 'a'\ndef mk(): return open('a.txt', 'r')\n",
                2: "from app.h_ok import job, find, mk\nasync def run():\n    await job()\n    u = find(1)\n    with mk() as fh:\n        _ = fh.read()\n    return u.upper() if u is not None else ''\n",
            },
            [],
        ),
    ]


def run_phase15_benchmark() -> dict[str, Any]:
    cases = _build_benchmark_cases()
    graph_svc = ProjectGraphService()
    t0 = time.perf_counter()

    overall = Counter(tp=0, fp=0, tn=0, fn=0)
    case_level = Counter(tp=0, fp=0, tn=0, fn=0)
    by_cat: dict[str, Counter[str]] = defaultdict(lambda: Counter(tp=0, fp=0, tn=0, fn=0))
    by_rule: dict[str, Counter[str]] = defaultdict(lambda: Counter(tp=0, fp=0, fn=0))

    for _cid, cat, pfiles, srcs, expected_rules in cases:
        res_map, _ = graph_svc.analyze_dependencies(pfiles, srcs, is_full_project=True)
        detected = sorted(
            {
                f.rule_id
                for items in res_map.values()
                for f in items
                if f.rule_id
                and (
                    f.rule_id.startswith(("PY017", "PY018", "PY019", "PY020", "PY021", "PY022", "PY023", "PY024"))
                    or f.rule_id.startswith(("JS-W0", "TS-W0", "ASYNC", "RES", "FWRT", "XRT"))
                )
            }
        )
        exp_set = set(expected_rules)
        det_set = set(detected)

        if not exp_set:
            if not det_set:
                overall["tn"] += 1
                case_level["tn"] += 1
                by_cat[cat]["tn"] += 1
            else:
                overall["fp"] += len(det_set)
                case_level["fp"] += 1
                by_cat[cat]["fp"] += len(det_set)
                for r in det_set:
                    by_rule[r]["fp"] += 1
        else:
            tp_r = exp_set & det_set
            fp_r = det_set - exp_set
            fn_r = exp_set - det_set
            overall["tp"] += len(tp_r)
            overall["fp"] += len(fp_r)
            overall["fn"] += len(fn_r)
            by_cat[cat]["tp"] += len(tp_r)
            by_cat[cat]["fp"] += len(fp_r)
            by_cat[cat]["fn"] += len(fn_r)
            for r in tp_r:
                by_rule[r]["tp"] += 1
            for r in fp_r:
                by_rule[r]["fp"] += 1
            for r in fn_r:
                by_rule[r]["fn"] += 1
            if not fn_r and not fp_r:
                case_level["tp"] += 1
            elif fn_r:
                case_level["fn"] += 1
            else:
                case_level["fp"] += 1

    latency_ms = round((time.perf_counter() - t0) * 1000, 2)
    return {
        "case_count": len(cases),
        "excluded_cases": _EXCLUDED_CASES,
        "excluded_count": len(_EXCLUDED_CASES),
        "latency_ms": latency_ms,
        "rule_instance_metrics": _compute_metrics_dict(overall["tp"], overall["fp"], overall["tn"], overall["fn"]),
        "case_level_metrics": _compute_metrics_dict(case_level["tp"], case_level["fp"], case_level["tn"], case_level["fn"]),
        "by_category": {k: _compute_metrics_dict(c["tp"], c["fp"], c["tn"], c["fn"]) for k, c in sorted(by_cat.items())},
        "by_rule": {k: _compute_metrics_dict(c["tp"], c["fp"], 0, c["fn"]) for k, c in sorted(by_rule.items())},
    }


def run_phase15_performance_suite(runs: int = 3) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for total_files in (100, 250, 500, 1000):
        pfiles: list[ProjectFile] = []
        srcs: dict[int, str] = {}
        for i in range(total_files):
            fid = i + 1
            if i % 2 == 0:
                rel, lang = f"app/m_{i}.py", "Python"
                src = f"def fn_{i}(x: int) -> int:\n    return x + {i}\n"
            else:
                rel, lang = f"src/c_{i}.ts", "TypeScript"
                src = f"export function fn_{i}(x: number): number {{ return x + {i}; }}\n"
            pfiles.append(_pf(fid, rel, lang, size_bytes=len(src.encode("utf-8"))))
            srcs[fid] = src

        runtimes, memories = [], []
        last_builds = 0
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
            req_cache: dict[int, ModuleIndex] = {}
            graph_svc.analyze_dependencies(pfiles, srcs, is_full_project=True, precomputed_indices=req_cache)
            elapsed_ms = (time.perf_counter() - t0) * 1000
            _cur, peak = tracemalloc.get_traced_memory()
            tracemalloc.stop()

            runtimes.append(elapsed_ms)
            memories.append(peak / 1024)
            last_builds = build_count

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
            }
        )
    return results


def test_phase15_benchmarks_performance_and_repair_compat(tmp_path: Path) -> None:
    r1 = run_phase15_benchmark()
    r2 = run_phase15_benchmark()
    assert r1["rule_instance_metrics"] == r2["rule_instance_metrics"]
    assert r1["case_level_metrics"] == r2["case_level_metrics"]
    assert r1["excluded_count"] == 3
    assert r1["rule_instance_metrics"]["precision"] >= 0.95
    assert r1["rule_instance_metrics"]["recall"] >= 0.95

    perf = run_phase15_performance_suite(runs=3)
    assert [row["files"] for row in perf] == [100, 250, 500, 1000]
    for row in perf:
        assert row["duplicate_index_builds"] == 0
        assert row["median_runtime_ms"] < 15000

    # Phase 15.10: Full repair lifecycle compatibility on PY021 (unclosed file)
    ws = tmp_path.resolve() / "ws"
    proj_dir = ws / "p15_repair"
    proj_dir.mkdir(parents=True)
    settings = Settings(
        app_env="test",
        database_url=f"sqlite:///{(tmp_path.resolve() / 'p15.db').as_posix()}",
        gemini_api_key="AIzaFakePhase15RepairKey1234567890",
        gemini_model="gemini-2.5-flash",
        allowed_workspace_roots=[str(ws)],
        admin_password=TEST_ADMIN_PASSWORD,
    )
    py_orig = "def load_cfg():\n    f = open('cfg.txt', 'r')\n    return f.read()\n"
    py_fixed = "def load_cfg():\n    with open('cfg.txt', 'r') as f:\n        return f.read()\n"
    with TestClient(create_app(settings)) as client:
        login_test_client(client)
        pid = client.post("/api/v1/projects", json={"name": "p15", "root_path": str(proj_dir)}).json()["id"]
        created = client.post(
            f"/api/v1/projects/{pid}/files/create",
            json={"relative_path": "app/loader.py", "content": py_orig},
        ).json()
        run = client.post(f"/api/v1/projects/{pid}/analyze", json={"use_gemini": False}).json()
        fid = next(
            f["id"]
            for f in client.get(f"/api/v1/analyses/{run['id']}/findings").json()
            if f["rule_id"] == "PY021"
        )
        payload = json.dumps(
            {
                "summary": "Use context manager",
                "explanation": "Wrap open() in with statement.",
                "expected_impact": "Guarantees file handle closure.",
                "potential_risks": "None.",
                "verification_recommendations": "Re-run analysis.",
                "proposed_content": py_fixed,
            }
        )
        with patch.object(GeminiRepairService, "_call_gemini_sync", return_value=payload):
            rep = client.post(
                "/api/v1/repairs/generate",
                json={
                    "project_id": pid,
                    "file_id": created["id"],
                    "analysis_id": run["id"],
                    "finding_id": fid,
                    "expected_sha256": created["sha256_hash"],
                },
            )
        assert rep.status_code == 201
        rid = rep.json()["id"]
        assert rep.json()["approval_status"] == "awaiting_approval"
        assert (proj_dir / "app" / "loader.py").read_text(encoding="utf-8") == py_orig
        assert client.get(f"/api/v1/repairs/{rid}/preview").status_code == 200
        assert client.post(f"/api/v1/repairs/{rid}/approve", json={"notes": "approved"}).status_code == 200
        app_res = client.post(
            f"/api/v1/repairs/{rid}/apply",
            json={"expected_original_sha256": created["sha256_hash"]},
        )
        assert app_res.status_code == 200
        assert (proj_dir / "app" / "loader.py").read_text(encoding="utf-8") == py_fixed
        assert client.post(f"/api/v1/repairs/{rid}/verify").json()["verification_status"] == "passed"
        assert (
            client.post(
                f"/api/v1/repairs/{rid}/rollback",
                json={"expected_current_sha256": app_res.json()["proposed_sha256"]},
            ).status_code
            == 200
        )
        assert (proj_dir / "app" / "loader.py").read_text(encoding="utf-8") == py_orig
