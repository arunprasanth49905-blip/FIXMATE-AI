"""Phase 16.7, 16.8 & 16.10: Interprocedural data-flow benchmarks, scalability, and repair compatibility."""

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
        "id": "excl_p16_dynamic_reflection",
        "category": "Python",
        "reason": "Dynamic getattr()/globals() dispatch cannot be statically resolved without code execution.",
    },
    {
        "id": "excl_p16_runtime_monkeypatch",
        "category": "CrossFile",
        "reason": "Runtime monkeypatching of imported module attributes is out of scope for static summaries.",
    },
    {
        "id": "excl_p16_eval_exec_callgraph",
        "category": "JavaScript",
        "reason": "Dynamic eval()/Function() call targets cannot be mapped into static call-graph summaries.",
    },
]


def _build_benchmark_cases() -> list[tuple[str, str, list[ProjectFile], dict[int, str], list[str]]]:
    return [
        # 1. Python DF001-DF006 positive
        (
            "p16_py_df_pos",
            "Python",
            [_pf(1, "app/df_pos.py", "Python")],
            {
                1: (
                    "from typing import Optional\nfrom pydantic import BaseModel\n"
                    "class P(BaseModel):\n    bio: Optional[str] = None\n"
                    "def find(x: int):\n    return None if x < 0 else 'ok'\n"
                    "def wrap(x: int):\n    return find(x)\n"
                    "def use_s(s: str) -> str:\n    return s.upper()\n"
                    "def div(a: int, b: int) -> float:\n    return a / b\n"
                    "def mk():\n    return open('x.txt', 'r')\n"
                    "async def job():\n    return [1]\n"
                    "def bad(n: int, p: P):\n"
                    "    u = wrap(1)\n    a = u.upper()\n"
                    "    b = use_s(None)\n"
                    "    c = div(10, n)\n"
                    "    fh = mk()\n"
                    "    co = job()\n    d = co.append\n"
                    "    e = use_s(p.bio)\n"
                    "    return a, b, c, d, e\n"
                )
            },
            ["DF001", "DF002", "DF003", "DF004", "DF005", "DF006"],
        ),
        # 2. Python DF001-DF006 negative (properly guarded)
        (
            "p16_py_df_neg",
            "Python",
            [_pf(1, "app/df_neg.py", "Python")],
            {
                1: (
                    "from typing import Optional\nfrom pydantic import BaseModel\n"
                    "class P(BaseModel):\n    bio: Optional[str] = None\n"
                    "def find(x: int):\n    return None if x < 0 else 'ok'\n"
                    "def use_s(s: Optional[str]) -> str:\n    if s is None:\n        return ''\n    return s.upper()\n"
                    "def div(a: int, b: int) -> float:\n    if not b:\n        return 0.0\n    return a / b\n"
                    "def mk():\n    return open('x.txt', 'r')\n"
                    "async def job():\n    return [1]\n"
                    "async def good(n: int, p: P):\n"
                    "    u = find(1)\n    a = u.upper() if u is not None else ''\n"
                    "    b = use_s(None)\n"
                    "    c = div(10, n)\n"
                    "    with mk() as fh:\n        _ = fh.read()\n"
                    "    co = await job()\n"
                    "    if p.bio is not None:\n        _ = use_s(p.bio)\n"
                    "    return a, b, c, co\n"
                )
            },
            [],
        ),
        # 3. TypeScript TS-DF001..004 positive
        (
            "p16_ts_df_pos",
            "TypeScript",
            [_pf(1, "src/u.ts", "TypeScript"), _pf(2, "src/p.ts", "TypeScript")],
            {
                1: "export function rem(i: number): { n: string } | null { if (i < 0) return null; return { n: 'a' }; }\n",
                2: (
                    "import { rem } from './u';\n"
                    "function loc(i: number) { if (i < 0) return null; return { n: 'b' }; }\n"
                    "function rd(o: { n: string }) { return o.n; }\n"
                    "async function ld() { return { c: 1 }; }\n"
                    "export function bad() {\n"
                    "  const a = loc(1);\n  const x = a.n;\n"
                    "  rd(null);\n"
                    "  const p = ld();\n  const y = p.c;\n"
                    "  const r = rem(1);\n  return r.n + x + y;\n"
                    "}\n"
                ),
            },
            ["TS-DF001", "TS-DF002", "TS-DF003", "TS-DF004"],
        ),
        # 4. TypeScript negative
        (
            "p16_ts_df_neg",
            "TypeScript",
            [_pf(1, "src/u.ts", "TypeScript"), _pf(2, "src/ok.ts", "TypeScript")],
            {
                1: "export function rem(i: number): { n: string } | null { if (i < 0) return null; return { n: 'a' }; }\n",
                2: (
                    "import { rem } from './u';\n"
                    "function rd(o: { n: string } | null) { if (!o) return ''; return o.n; }\n"
                    "async function ld() { return { c: 1 }; }\n"
                    "export async function good() {\n"
                    "  const r = rem(1);\n  const x = r?.n ?? '';\n"
                    "  rd(null);\n  const p = await ld();\n  return x + String(p.c);\n"
                    "}\n"
                ),
            },
            [],
        ),
        # 5. JavaScript JS-DF001..004 positive
        (
            "p16_js_df_pos",
            "JavaScript",
            [_pf(1, "src/u.js", "JavaScript"), _pf(2, "src/p.js", "JavaScript")],
            {
                1: "export function rem(i) { if (i < 0) return null; return { n: 'a' }; }\n",
                2: (
                    "import { rem } from './u';\n"
                    "function loc(i) { if (i < 0) return null; return { n: 'b' }; }\n"
                    "function rd(o) { return o.n; }\n"
                    "async function ld() { return { c: 1 }; }\n"
                    "export function bad() {\n"
                    "  const a = loc(1);\n  const x = a.n;\n"
                    "  rd(undefined);\n"
                    "  const p = ld();\n  const y = p.c;\n"
                    "  const r = rem(1);\n  return r.n + x + y;\n"
                    "}\n"
                ),
            },
            ["JS-DF001", "JS-DF002", "JS-DF003", "JS-DF004"],
        ),
        # 6. JavaScript negative (guarded + circular safe)
        (
            "p16_js_df_neg",
            "JavaScript",
            [_pf(1, "src/u.js", "JavaScript"), _pf(2, "src/ok.js", "JavaScript")],
            {
                1: "export function rem(i) { if (i < 0) return null; return { n: 'a' }; }\n",
                2: (
                    "import { rem } from './u';\n"
                    "export async function good() {\n"
                    "  const r = rem(1);\n"
                    "  if (!r) return '';\n"
                    "  return r.n;\n"
                    "}\n"
                ),
            },
            [],
        ),
    ]


def run_phase16_benchmark() -> dict[str, Any]:
    cases = _build_benchmark_cases()
    graph_svc = ProjectGraphService()
    t0 = time.perf_counter()

    overall = Counter(tp=0, fp=0, tn=0, fn=0)
    case_level = Counter(tp=0, fp=0, tn=0, fn=0)
    by_lang: dict[str, Counter[str]] = defaultdict(lambda: Counter(tp=0, fp=0, tn=0, fn=0))
    by_rule: dict[str, Counter[str]] = defaultdict(lambda: Counter(tp=0, fp=0, fn=0))

    for _cid, lang, pfiles, srcs, expected_rules in cases:
        res_map, _ = graph_svc.analyze_dependencies(pfiles, srcs, is_full_project=True)
        detected = sorted(
            {
                f.rule_id
                for items in res_map.values()
                for f in items
                if f.rule_id and (f.rule_id.startswith("DF0") or f.rule_id.startswith(("JS-DF", "TS-DF")))
            }
        )
        exp_set = set(expected_rules)
        det_set = set(detected)

        if not exp_set:
            if not det_set:
                overall["tn"] += 1
                case_level["tn"] += 1
                by_lang[lang]["tn"] += 1
            else:
                overall["fp"] += len(det_set)
                case_level["fp"] += 1
                by_lang[lang]["fp"] += len(det_set)
                for r in det_set:
                    by_rule[r]["fp"] += 1
        else:
            tp_r = exp_set & det_set
            fp_r = det_set - exp_set
            fn_r = exp_set - det_set
            overall["tp"] += len(tp_r)
            overall["fp"] += len(fp_r)
            overall["fn"] += len(fn_r)
            by_lang[lang]["tp"] += len(tp_r)
            by_lang[lang]["fp"] += len(fp_r)
            by_lang[lang]["fn"] += len(fn_r)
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
        "benchmark_type": "synthetic",
        "case_count": len(cases),
        "excluded_cases": _EXCLUDED_CASES,
        "excluded_count": len(_EXCLUDED_CASES),
        "latency_ms": latency_ms,
        "rule_instance_metrics": _compute_metrics_dict(overall["tp"], overall["fp"], overall["tn"], overall["fn"]),
        "case_level_metrics": _compute_metrics_dict(case_level["tp"], case_level["fp"], case_level["tn"], case_level["fn"]),
        "by_language": {k: _compute_metrics_dict(c["tp"], c["fp"], c["tn"], c["fn"]) for k, c in sorted(by_lang.items())},
        "by_rule": {k: _compute_metrics_dict(c["tp"], c["fp"], 0, c["fn"]) for k, c in sorted(by_rule.items())},
    }


def run_phase16_performance_suite(runs: int = 3) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for total_files in (100, 250, 500, 1000):
        pfiles: list[ProjectFile] = []
        srcs: dict[int, str] = {}
        for i in range(total_files):
            fid = i + 1
            if i % 2 == 0:
                rel, lang = f"app/m_{i}.py", "Python"
                nxt = (i + 2) % total_files
                src = (
                    f"from app.m_{nxt} import fn_{nxt}\n" if total_files >= 4 else ""
                ) + f"def fn_{i}(x: int) -> int:\n    return x + {i}\n"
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


def test_phase16_benchmarks_scalability_and_repair_compat(tmp_path: Path) -> None:
    r1 = run_phase16_benchmark()
    r2 = run_phase16_benchmark()
    assert r1["benchmark_type"] == "synthetic"
    assert r1["rule_instance_metrics"] == r2["rule_instance_metrics"]
    assert r1["case_level_metrics"] == r2["case_level_metrics"]
    assert r1["excluded_count"] == 3
    assert r1["rule_instance_metrics"]["precision"] >= 0.95
    assert r1["rule_instance_metrics"]["recall"] >= 0.95

    perf = run_phase16_performance_suite(runs=3)
    assert [row["files"] for row in perf] == [100, 250, 500, 1000]
    for row in perf:
        assert row["duplicate_index_builds"] == 0
        assert row["median_runtime_ms"] < 15000

    # Phase 16.10: Full repair lifecycle compatibility on DF001
    ws = tmp_path.resolve() / "ws"
    proj_dir = ws / "p16_repair"
    proj_dir.mkdir(parents=True)
    settings = Settings(
        app_env="test",
        database_url=f"sqlite:///{(tmp_path.resolve() / 'p16.db').as_posix()}",
        gemini_api_key="AIzaFakePhase16RepairKey1234567890",
        gemini_model="gemini-2.5-flash",
        allowed_workspace_roots=[str(ws)],
        admin_password=TEST_ADMIN_PASSWORD,
    )
    py_orig = "def find(x: int):\n    return None if x < 0 else 'ok'\ndef go(x: int):\n    v = find(x)\n    return v.upper()\n"
    py_fixed = "def find(x: int):\n    return None if x < 0 else 'ok'\ndef go(x: int):\n    v = find(x)\n    return v.upper() if v is not None else ''\n"
    with TestClient(create_app(settings)) as client:
        login_test_client(client)
        pid = client.post("/api/v1/projects", json={"name": "p16", "root_path": str(proj_dir)}).json()["id"]
        created = client.post(
            f"/api/v1/projects/{pid}/files/create",
            json={"relative_path": "app/svc.py", "content": py_orig},
        ).json()
        run = client.post(f"/api/v1/projects/{pid}/analyze", json={"use_gemini": False}).json()
        fid = next(
            f["id"]
            for f in client.get(f"/api/v1/analyses/{run['id']}/findings").json()
            if f["rule_id"] == "DF001"
        )
        payload = json.dumps(
            {
                "summary": "Guard nullable return",
                "explanation": "Check v is not None before .upper().",
                "expected_impact": "Prevents AttributeError on None.",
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
        assert (proj_dir / "app" / "svc.py").read_text(encoding="utf-8") == py_orig
        assert client.get(f"/api/v1/repairs/{rid}/preview").status_code == 200
        assert client.post(f"/api/v1/repairs/{rid}/approve", json={"notes": "ok"}).status_code == 200
        app_res = client.post(
            f"/api/v1/repairs/{rid}/apply",
            json={"expected_original_sha256": created["sha256_hash"]},
        )
        assert app_res.status_code == 200
        assert (proj_dir / "app" / "svc.py").read_text(encoding="utf-8") == py_fixed
        assert client.post(f"/api/v1/repairs/{rid}/verify").json()["verification_status"] == "passed"
        assert (
            client.post(
                f"/api/v1/repairs/{rid}/rollback",
                json={"expected_current_sha256": app_res.json()["proposed_sha256"]},
            ).status_code
            == 200
        )
        assert (proj_dir / "app" / "svc.py").read_text(encoding="utf-8") == py_orig
