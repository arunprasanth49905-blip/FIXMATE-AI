"""Phase 12.7 & 12.8: Framework-aware benchmark suite (React, FastAPI, SQLAlchemy) and performance validation."""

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


def _make_pf(fid: int, path: str, lang: str, size_bytes: int = 256) -> ProjectFile:
    return ProjectFile(
        id=fid,
        project_id=1,
        relative_path=path,
        language=lang,
        size_bytes=size_bytes,
        status="active",
    )


# (case_id, framework_label, language, source_code, expected_rules)
_PHASE12_SINGLE_CASES: list[tuple[str, str, str, str, list[str]]] = [
    # --- React positive (REACT001-REACT005) ---
    (
        "p12_react001_cond_hook",
        "React",
        "TypeScript",
        "import { useState } from 'react';\nexport function Panel({ show }: { show: boolean }) {\n  if (show) {\n    const [v] = useState(0);\n    return <div>{v}</div>;\n  }\n  return null;\n}\n",
        ["REACT001"],
    ),
    (
        "p12_react002_outside_hook",
        "React",
        "JavaScript",
        "import { useState } from 'react';\nfunction loadHelper() {\n  const [x] = useState(1);\n  return x;\n}\n",
        ["REACT002"],
    ),
    (
        "p12_react003_state_mutation",
        "React",
        "TypeScript",
        "import { useState } from 'react';\nexport function ListBox() {\n  const [items, setItems] = useState<string[]>([]);\n  const add = () => { items.push('a'); setItems(items); };\n  return <button onClick={add} />;\n}\n",
        ["REACT003"],
    ),
    (
        "p12_react004_async_effect",
        "React",
        "TypeScript",
        "import { useEffect } from 'react';\nexport function Poller() {\n  useEffect(async () => {\n    await Promise.resolve();\n  }, []);\n  return null;\n}\n",
        ["REACT004"],
    ),
    (
        "p12_react005_missing_cleanup",
        "React",
        "JavaScript",
        "import { useEffect } from 'react';\nexport function Ticker() {\n  useEffect(() => {\n    setInterval(() => {}, 1000);\n  }, []);\n  return null;\n}\n",
        ["REACT005"],
    ),
    # --- React negative ---
    (
        "p12_react_clean_custom_hook_and_cleanup",
        "React",
        "TypeScript",
        "import { useEffect, useState } from 'react';\nexport function useWindowWidth() {\n  const [w, setW] = useState(0);\n  useEffect(() => {\n    const onResize = () => setW(window.innerWidth);\n    window.addEventListener('resize', onResize);\n    return () => window.removeEventListener('resize', onResize);\n  }, []);\n  return w;\n}\n",
        [],
    ),
    (
        "p12_react_clean_async_inner_effect",
        "React",
        "TypeScript",
        "import { useEffect, useState } from 'react';\nexport function UserView() {\n  const [name, setName] = useState('');\n  useEffect(() => {\n    async function load() { setName('ok'); }\n    void load();\n  }, []);\n  return <span>{name}</span>;\n}\n",
        [],
    ),
    # --- FastAPI positive (FASTAPI001-FASTAPI005) ---
    (
        "p12_fastapi001_blocking_async_route",
        "FastAPI",
        "Python",
        "import time\nfrom fastapi import FastAPI\napp = FastAPI()\n@app.get('/ping')\nasync def ping():\n    time.sleep(1)\n    return {'ok': True}\n",
        ["FASTAPI001"],
    ),
    (
        "p12_fastapi002_get_body",
        "FastAPI",
        "Python",
        "from fastapi import APIRouter, Body\nrouter = APIRouter()\n@router.get('/items')\ndef list_items(payload: dict = Body(...)):\n    return payload\n",
        ["FASTAPI002"],
    ),
    (
        "p12_fastapi003_return_http_exc",
        "FastAPI",
        "Python",
        "from fastapi import FastAPI, HTTPException\napp = FastAPI()\n@app.get('/item')\ndef get_item():\n    return HTTPException(status_code=404)\n",
        ["FASTAPI003"],
    ),
    (
        "p12_fastapi004_depends_in_body",
        "FastAPI",
        "Python",
        "from fastapi import FastAPI, Depends\napp = FastAPI()\ndef get_cfg():\n    return {}\n@app.get('/cfg')\ndef read_cfg():\n    cfg = Depends(get_cfg)\n    return cfg\n",
        ["FASTAPI004"],
    ),
    (
        "p12_fastapi005_dup_route",
        "FastAPI",
        "Python",
        "from fastapi import APIRouter\nrouter = APIRouter()\n@router.get('/users')\ndef list_a():\n    return []\n@router.get('/users')\ndef list_b():\n    return []\n",
        ["FASTAPI005"],
    ),
    # --- FastAPI negative ---
    (
        "p12_fastapi_clean_routes_and_depends",
        "FastAPI",
        "Python",
        "import asyncio\nfrom fastapi import APIRouter, Depends, HTTPException\nrouter = APIRouter()\ndef get_repo():\n    return {}\n@router.get('/users')\nasync def list_users(repo=Depends(get_repo)):\n    await asyncio.sleep(0)\n    if not repo:\n        raise HTTPException(status_code=404)\n    return repo\n",
        [],
    ),
    # --- SQLAlchemy positive (SQLA001-SQLA005) ---
    (
        "p12_sqla001_unawaited_async_session",
        "SQLAlchemy",
        "Python",
        "from sqlalchemy.ext.asyncio import AsyncSession\nasync def save_user(db: AsyncSession, obj) -> None:\n    db.add(obj)\n    db.commit()\n",
        ["SQLA001"],
    ),
    (
        "p12_sqla002_text_fstring",
        "SQLAlchemy",
        "Python",
        "from sqlalchemy import text\ndef build_q(uid: str):\n    return text(f'SELECT * FROM users WHERE id = {uid}')\n",
        ["SQLA002"],
    ),
    (
        "p12_sqla003_unclosed_manual_session",
        "SQLAlchemy",
        "Python",
        "from sqlalchemy.orm import Session\ndef count_rows(engine) -> int:\n    sess = Session(engine)\n    return 1\n",
        ["SQLA003"],
    ),
    (
        "p12_sqla004_use_after_close",
        "SQLAlchemy",
        "Python",
        "from sqlalchemy.orm import Session\ndef bad_reuse(db: Session) -> None:\n    db.close()\n    db.commit()\n",
        ["SQLA004"],
    ),
    (
        "p12_sqla005_refresh_before_flush",
        "SQLAlchemy",
        "Python",
        "from sqlalchemy.orm import Session\ndef create_item(db: Session, item) -> None:\n    db.add(item)\n    db.refresh(item)\n",
        ["SQLA005"],
    ),
    # --- SQLAlchemy negative ---
    (
        "p12_sqla_clean_sync_and_async",
        "SQLAlchemy",
        "Python",
        "from sqlalchemy import text\nfrom sqlalchemy.orm import Session\nfrom sqlalchemy.ext.asyncio import AsyncSession\ndef run_sync(engine, item) -> None:\n    with Session(engine) as sess:\n        sess.add(item)\n        sess.flush()\n        sess.refresh(item)\n        sess.execute(text('SELECT 1'))\n        sess.commit()\nasync def run_async(db: AsyncSession, item) -> None:\n    db.add(item)\n    await db.commit()\n",
        [],
    ),
]

_EXCLUDED_CASES: list[dict[str, str]] = [
    {
        "id": "excl_p12_react_custom_hook_hoc",
        "framework": "React",
        "reason": "Higher-order component wrappers dynamically returning components cannot be reliably verified without type/runtime evaluation.",
    },
    {
        "id": "excl_p12_fastapi_dynamic_include_router",
        "framework": "FastAPI",
        "reason": "Dynamically constructed APIRouter prefixes assembled via runtime loops are out of scope.",
    },
    {
        "id": "excl_p12_sqla_custom_session_wrapper",
        "framework": "SQLAlchemy",
        "reason": "Custom repository wrapper classes hiding AsyncSession methods cannot be resolved without interprocedural class-field tracking.",
    },
]


def run_phase12_benchmark() -> dict[str, Any]:
    """Run Phase 12 framework benchmark with separate rule-instance and case-level denominators."""
    static_svc = StaticAnalysisService()
    graph_svc = ProjectGraphService()

    overall = Counter(tp=0, fp=0, tn=0, fn=0)
    case_level = Counter(tp=0, fp=0, tn=0, fn=0)
    by_framework: dict[str, Counter[str]] = defaultdict(Counter)
    by_rule: dict[str, Counter[str]] = defaultdict(Counter)
    t_start = time.perf_counter()

    def _score_case(fw: str, exp_rules: list[str], actual_rules: list[str]) -> None:
        exp_c = Counter(exp_rules)
        act_c = Counter(actual_rules)
        for rid in set(exp_c) | set(act_c):
            tp = min(exp_c.get(rid, 0), act_c.get(rid, 0))
            fp = max(0, act_c.get(rid, 0) - exp_c.get(rid, 0))
            fn = max(0, exp_c.get(rid, 0) - act_c.get(rid, 0))
            overall["tp"] += tp
            overall["fp"] += fp
            overall["fn"] += fn
            by_framework[fw]["tp"] += tp
            by_framework[fw]["fp"] += fp
            by_framework[fw]["fn"] += fn
            by_rule[rid]["tp"] += tp
            by_rule[rid]["fp"] += fp
            by_rule[rid]["fn"] += fn

        if not exp_rules:
            if not actual_rules:
                overall["tn"] += 1
                case_level["tn"] += 1
                by_framework[fw]["tn"] += 1
            else:
                case_level["fp"] += 1
        else:
            if exp_c == act_c:
                case_level["tp"] += 1
            else:
                case_level["fn"] += 1

    for _cid, fw, lang, src, exp_rules in _PHASE12_SINGLE_CASES:
        findings, _ = static_svc.analyze_file(lang, src)
        fw_rules = [
            f.rule_id
            for f in findings
            if f.rule_id and f.rule_id.startswith(("REACT", "FASTAPI", "SQLA"))
        ]
        _score_case(fw, exp_rules, fw_rules)

    # Cross-file FastAPI + SQLAlchemy AsyncSession dependency positive & negative
    pfs = [_make_pf(1, "db.py", "Python"), _make_pf(2, "routes.py", "Python")]
    cf_pos = {
        1: "from typing import AsyncGenerator\nfrom sqlalchemy.ext.asyncio import AsyncSession\nasync def get_db() -> AsyncGenerator[AsyncSession, None]:\n    yield None  # type: ignore\n",
        2: "from fastapi import APIRouter, Depends\nfrom db import get_db\nrouter = APIRouter()\n@router.post('/u')\nasync def create_u(db=Depends(get_db)):\n    db.commit()\n",
    }
    g_pos, _ = graph_svc.analyze_dependencies(pfs, cf_pos, is_full_project=True)
    _score_case(
        "Cross-File",
        ["SQLA001"],
        [f.rule_id for f in g_pos.get(2, []) if f.rule_id and f.rule_id.startswith("SQLA")],
    )

    cf_neg = {
        1: cf_pos[1],
        2: "from fastapi import APIRouter, Depends\nfrom db import get_db\nrouter = APIRouter()\n@router.post('/u')\nasync def create_u(db=Depends(get_db)):\n    await db.commit()\n",
    }
    g_neg, _ = graph_svc.analyze_dependencies(pfs, cf_neg, is_full_project=True)
    _score_case(
        "Cross-File",
        [],
        [f.rule_id for f in g_neg.get(2, []) if f.rule_id and f.rule_id.startswith("SQLA")],
    )

    latency_ms = round((time.perf_counter() - t_start) * 1000, 2)
    return {
        "case_count": len(_PHASE12_SINGLE_CASES) + 2,
        "excluded_cases": _EXCLUDED_CASES,
        "excluded_count": len(_EXCLUDED_CASES),
        "latency_ms": latency_ms,
        "rule_instance_metrics": _compute_metrics_dict(
            overall["tp"], overall["fp"], overall["tn"], overall["fn"]
        ),
        "case_level_metrics": _compute_metrics_dict(
            case_level["tp"], case_level["fp"], case_level["tn"], case_level["fn"]
        ),
        "by_framework": {
            k: _compute_metrics_dict(c["tp"], c["fp"], c["tn"], c["fn"])
            for k, c in sorted(by_framework.items())
        },
        "by_rule": {
            k: _compute_metrics_dict(c["tp"], c["fp"], 0, c["fn"])
            for k, c in sorted(by_rule.items())
        },
    }


def run_phase12_performance_suite(runs: int = 3) -> list[dict[str, Any]]:
    """Measure median runtime, per-file cost, peak memory, and index builds on multi-framework projects."""
    static_svc = StaticAnalysisService()
    results: list[dict[str, Any]] = []

    for total_files in (100, 250, 500, 1000):
        pfiles: list[ProjectFile] = []
        srcs: dict[int, str] = {}
        for i in range(total_files):
            fid = i + 1
            mod = i % 3
            if mod == 0:
                rel = f"api/route_{i}.py"
                lang = "Python"
                src = (
                    "from fastapi import APIRouter\n"
                    f"router_{i} = APIRouter()\n"
                    f"@router_{i}.get('/r{i}')\n"
                    f"async def ep_{i}():\n    return {{'id': {i}}}\n"
                )
            elif mod == 1:
                rel = f"db/repo_{i}.py"
                lang = "Python"
                src = (
                    "from sqlalchemy.ext.asyncio import AsyncSession\n"
                    f"async def save_{i}(db: AsyncSession) -> None:\n    await db.commit()\n"
                )
            else:
                rel = f"web/Comp{i}.tsx"
                lang = "TypeScript"
                src = (
                    "import { useState } from 'react';\n"
                    f"export function Comp{i}() {{ const [v] = useState({i}); return <div>{{v}}</div>; }}\n"
                )
            pfiles.append(_make_pf(fid, rel, lang, size_bytes=len(src.encode("utf-8"))))
            srcs[fid] = src

        runtimes: list[float] = []
        memories: list[float] = []
        last_builds = 0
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
            g_findings, _ = graph_svc.analyze_dependencies(
                pfiles, srcs, is_full_project=True, precomputed_indices=req_cache
            )
            findings_count += sum(len(v) for v in g_findings.values())
            elapsed_ms = (time.perf_counter() - t0) * 1000
            _cur, peak = tracemalloc.get_traced_memory()
            tracemalloc.stop()

            runtimes.append(elapsed_ms)
            memories.append(peak / 1024)
            last_builds = build_count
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
                "findings_produced": last_findings,
            }
        )
    return results


def test_phase12_framework_benchmarks_and_performance() -> None:
    r1 = run_phase12_benchmark()
    r2 = run_phase12_benchmark()
    assert r1["rule_instance_metrics"] == r2["rule_instance_metrics"]
    assert r1["case_level_metrics"] == r2["case_level_metrics"]
    assert r1["excluded_count"] == 3
    assert r1["rule_instance_metrics"]["precision"] >= 0.95
    assert r1["rule_instance_metrics"]["recall"] >= 0.95
    assert r1["case_level_metrics"]["accuracy"] >= 0.95

    perf = run_phase12_performance_suite(runs=3)
    assert [row["files"] for row in perf] == [100, 250, 500, 1000]
    for row in perf:
        assert row["duplicate_index_builds"] == 0
        assert row["median_runtime_ms"] < 15000
