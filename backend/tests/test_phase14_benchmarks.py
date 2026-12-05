"""Phase 14.8 & 14.9: Full-stack integration benchmarks, performance scaling, and repair compatibility."""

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
        "id": "excl_p14_dynamic_url_builder",
        "category": "API",
        "reason": "Dynamically assembled URL strings from runtime helper functions are conservatively excluded.",
    },
    {
        "id": "excl_p14_graphql_codegen",
        "category": "Response",
        "reason": "GraphQL schema introspection and dynamic field selection are out of scope.",
    },
    {
        "id": "excl_p14_runtime_middleware_auth",
        "category": "Auth",
        "reason": "Custom external ASGI/WSGI auth middleware configured outside project files is excluded.",
    },
]


def _build_benchmark_cases() -> list[tuple[str, str, list[ProjectFile], dict[int, str], list[str]]]:
    return [
        # 1. API001-API005 positive
        (
            "p14_api_endpoints_pos",
            "API",
            [_pf(1, "b/a.py", "Python"), _pf(2, "b/b.py", "Python"), _pf(3, "f/app.ts", "TypeScript")],
            {
                1: "from fastapi import APIRouter, FastAPI\napp = FastAPI()\nr = APIRouter(prefix='/api/v1')\n@r.get('/users')\ndef u1(): return []\napp.include_router(r, prefix='/api/v1')\n",
                2: "from fastapi import APIRouter, FastAPI\napp = FastAPI()\nr = APIRouter(prefix='/api/v1')\n@r.get('/users')\ndef u2(): return []\napp.include_router(r, prefix='/api/v1')\n",
                3: "export async function go() {\n  await fetch('/api/v1/nope');\n  await fetch('/api/v1/users', { method: 'POST' });\n  await fetch('/api/v1/users', { method: 'GET', body: JSON.stringify({ x: 1 }) });\n  await fetch('/users');\n}\n",
            },
            ["API003", "API001", "API002", "API004", "API005"],
        ),
        # 2. API001-API005 negative (dynamic + matching + external)
        (
            "p14_api_endpoints_neg",
            "API",
            [_pf(1, "b/app.py", "Python"), _pf(2, "f/app.ts", "TypeScript")],
            {
                1: "from fastapi import FastAPI\napp = FastAPI()\n@app.get('/items')\ndef items(): return []\n",
                2: "export async function ok(dynUrl: string) {\n  await fetch('/items');\n  await fetch('https://api.external.org/ping');\n  await fetch(dynUrl);\n}\n",
            },
            [],
        ),
        # 3. API006-API015 + FPC001 positive
        (
            "p14_req_resp_pos",
            "Request/Response",
            [_pf(1, "b/api.py", "Python"), _pf(2, "f/api.ts", "TypeScript")],
            {
                1: (
                    "from typing import Optional\nfrom fastapi import FastAPI\nfrom pydantic import BaseModel, ConfigDict, Field\n"
                    "class InM(BaseModel):\n    model_config = ConfigDict(extra='forbid')\n    title: str\n    count: int\n"
                    "class OutM(BaseModel):\n    id: int\n    bio: Optional[str] = None\n    user_name: str = Field(alias='userName')\n"
                    "app = FastAPI()\n"
                    "@app.get('/q')\ndef q(term: str): return []\n"
                    "@app.post('/in')\ndef create(b: InM): return b\n"
                    "@app.get('/u/{uid}', response_model=OutM)\ndef get_u(uid: int): return {'id': uid, 'userName': 'x'}\n"
                    "@app.get('/u', response_model=list[OutM])\ndef list_u(): return []\n"
                ),
                2: (
                    "interface OutTS { id: string; extraProp: string; }\n"
                    "export async function run() {\n"
                    "  await fetch('/q?p=1');\n"
                    "  await fetch('/in', { method: 'POST', body: JSON.stringify({ count: 'bad', wrong: 1 }) });\n"
                    "  await fetch('/u/{uid}');\n"
                    "  const resp: OutTS = await fetch('/u/1');\n"
                    "  console.log(resp.bio.toUpperCase(), resp.user_name);\n"
                    "  const res = await fetch('/u');\n"
                    "  return res.items;\n"
                    "}\n"
                ),
            },
            ["API006", "API007", "API008", "API009", "API010", "API011", "API012", "API013", "API014", "API015", "FPC001"],
        ),
        # 4. API006-API015 negative
        (
            "p14_req_resp_neg",
            "Request/Response",
            [_pf(1, "b/api.py", "Python"), _pf(2, "f/api.ts", "TypeScript")],
            {
                1: (
                    "from typing import Optional\nfrom fastapi import FastAPI\nfrom pydantic import BaseModel\n"
                    "class InM(BaseModel):\n    title: str\n    count: int\n"
                    "class OutM(BaseModel):\n    id: int\n    bio: Optional[str] = None\n"
                    "app = FastAPI()\n"
                    "@app.post('/in')\ndef create(b: InM): return b\n"
                    "@app.get('/u/{uid}', response_model=OutM)\ndef get_u(uid: int): return {'id': uid, 'bio': None}\n"
                ),
                2: (
                    "interface OutTS { id: number; bio?: string; }\n"
                    "export async function ok(uid: number) {\n"
                    "  await fetch('/in', { method: 'POST', body: JSON.stringify({ title: 'a', count: 1 }) });\n"
                    "  const resp: OutTS = await fetch(`/u/${uid}`);\n"
                    "  return resp.bio?.toUpperCase() ?? resp.id;\n"
                    "}\n"
                ),
            },
            [],
        ),
        # 5. AUTH001-AUTH005 positive
        (
            "p14_auth_pos",
            "Auth",
            [_pf(1, "b/auth.py", "Python"), _pf(2, "f/auth.ts", "TypeScript")],
            {
                1: (
                    "from fastapi import Cookie, Depends, FastAPI\nfrom fastapi.security import HTTPBearer\n"
                    "app = FastAPI()\nsec = HTTPBearer()\ndef get_current_user(c=Depends(sec)): return c\n"
                    "@app.get('/me')\ndef me(u=Depends(get_current_user)): return u\n"
                    "@app.get('/ck')\ndef ck(session_token: str = Cookie(...)): return {}\n"
                ),
                2: (
                    "export async function bad(t: string) {\n"
                    "  await fetch('/me', { headers: { Authorization: t } });\n"
                    "  await fetch('/me', { headers: { Authorization: 'Basic xyz' } });\n"
                    "  await fetch('/ck', { credentials: 'omit' });\n"
                    "  await fetch('/auth/refresh', { method: 'POST' });\n"
                    "}\n"
                ),
            },
            ["AUTH002", "AUTH004", "AUTH003", "AUTH005"],
        ),
        # 6. AUTH001 positive (no auth mechanism anywhere)
        (
            "p14_auth001_pos",
            "Auth",
            [_pf(1, "b/auth.py", "Python"), _pf(2, "f/auth.ts", "TypeScript")],
            {
                1: "from fastapi import Depends, FastAPI\nfrom fastapi.security import HTTPBearer\napp = FastAPI()\nsec = HTTPBearer()\ndef get_current_user(c=Depends(sec)): return c\n@app.get('/me')\ndef me(u=Depends(get_current_user)): return u\n",
                2: "export const getMe = () => fetch('/me');\n",
            },
            ["AUTH001"],
        ),
        # 7. AUTH negative (centralized interceptor)
        (
            "p14_auth_neg",
            "Auth",
            [_pf(1, "b/auth.py", "Python"), _pf(2, "f/client.ts", "TypeScript"), _pf(3, "f/page.ts", "TypeScript")],
            {
                1: "from fastapi import Depends, FastAPI\nfrom fastapi.security import HTTPBearer\napp = FastAPI()\nsec = HTTPBearer()\ndef get_current_user(c=Depends(sec)): return c\n@app.get('/me')\ndef me(u=Depends(get_current_user)): return u\n",
                2: "import axios from 'axios';\nexport const api = axios.create({ baseURL: '/' });\napi.interceptors.request.use((c) => { c.headers.Authorization = `Bearer ${localStorage.getItem('t')}`; return c; });\n",
                3: "import { api } from './client';\nexport const load = () => api.get('/me');\n",
            },
            [],
        ),
        # 8. FPC002-FPC005 positive
        (
            "p14_fpc_pos",
            "FastAPI+Pydantic",
            [_pf(1, "b/app.py", "Python")],
            {
                1: (
                    "from fastapi import FastAPI\nfrom pydantic import BaseModel, Field\n"
                    "class Out(BaseModel):\n    id: int\n    user_name: str = Field(alias='userName')\n"
                    "app = FastAPI()\n"
                    "@app.get('/a', response_model=Out)\ndef a(): return {'id': 1}\n"
                    "@app.get('/b', response_model=Out)\ndef b(): return {'id': None, 'userName': 'x'}\n"
                    "@app.get('/c', response_model=Out)\ndef c(): return {'id': 1, 'user_name': 'x'}\n"
                    "@app.delete('/d', status_code=204)\ndef d(): return {'ok': True}\n"
                ),
            },
            ["FPC002", "FPC003", "FPC004", "FPC005"],
        ),
        # 9. FPC002-FPC005 negative
        (
            "p14_fpc_neg",
            "FastAPI+Pydantic",
            [_pf(1, "b/app.py", "Python")],
            {
                1: (
                    "from fastapi import FastAPI\nfrom pydantic import BaseModel, ConfigDict, Field\n"
                    "class Out(BaseModel):\n    model_config = ConfigDict(populate_by_name=True)\n    id: int\n    user_name: str = Field(alias='userName')\n"
                    "app = FastAPI()\n"
                    "@app.get('/a', response_model=Out)\ndef a(): return {'id': 1, 'user_name': 'x'}\n"
                    "@app.delete('/d', status_code=204)\ndef d(): return None\n"
                ),
            },
            [],
        ),
        # 10. FSQL001-FSQL005 positive
        (
            "p14_fsql_pos",
            "Flask+SQLAlchemy",
            [_pf(1, "b/app.py", "Python")],
            {
                1: (
                    "from flask import Flask, g\nfrom sqlalchemy.orm import Session\nfrom sqlalchemy.ext.asyncio import AsyncSession\n"
                    "app = Flask(__name__)\nglobal_s = Session()\n"
                    "@app.before_request\ndef br(): g.db = Session()\n"
                    "@app.get('/a')\ndef a():\n    s = Session()\n    s.close()\n    s.commit()\n"
                    "@app.post('/b')\ndef b():\n    s = Session()\n    s.add(object())\n"
                    "@app.get('/c')\ndef c(db: AsyncSession): return 'ok'\n"
                ),
            },
            ["FSQL005", "FSQL002", "FSQL001", "FSQL003", "FSQL004"],
        ),
        # 11. FSQL negative (Flask-SQLAlchemy extension)
        (
            "p14_fsql_neg",
            "Flask+SQLAlchemy",
            [_pf(1, "b/app.py", "Python")],
            {
                1: "from flask import Flask\nfrom flask_sqlalchemy import SQLAlchemy\napp = Flask(__name__)\ndb = SQLAlchemy(app)\n@app.post('/a')\ndef a():\n    db.session.add(object())\n    db.session.commit()\n    return 'ok'\n",
            },
            [],
        ),
        # 12. DREACT001-DREACT005 positive
        (
            "p14_dreact_pos",
            "Django+React",
            [_pf(1, "b/views.py", "Python"), _pf(2, "b/urls.py", "Python"), _pf(3, "f/app.tsx", "TypeScript")],
            {
                1: "from django.http import JsonResponse\nfrom django.views.decorators.http import require_POST\n@require_POST\ndef mk(request):\n    t = request.POST['title']\n    return JsonResponse({'id': 1, 'title': t})\ndef det(request, oid: int): return JsonResponse({'id': oid})\n",
                2: "from django.urls import path\nfrom views import mk, det\nurlpatterns = [path('api/o', mk), path('api/o/<int:oid>', det)]\n",
                3: "interface O { id: number; total: number; }\nexport async function run() {\n  await fetch('/api/x');\n  await fetch('/api/o');\n  await fetch('/api/o/abc');\n  const resp: O = await fetch('/api/o', { method: 'POST', body: JSON.stringify({ w: 1 }) });\n  return resp;\n}\n",
            },
            ["DREACT001", "DREACT002", "DREACT003", "DREACT004", "DREACT005"],
        ),
        # 13. DREACT negative
        (
            "p14_dreact_neg",
            "Django+React",
            [_pf(1, "b/views.py", "Python"), _pf(2, "b/urls.py", "Python"), _pf(3, "f/app.tsx", "TypeScript")],
            {
                1: "from django.http import JsonResponse\nfrom django.views.decorators.http import require_POST\n@require_POST\ndef mk(request):\n    t = request.POST['title']\n    return JsonResponse({'id': 1, 'title': t})\n",
                2: "from django.urls import path\nfrom views import mk\nurlpatterns = [path('api/o', mk)]\n",
                3: "interface O { id: number; title: string; }\nexport async function ok() {\n  const resp: O = await fetch('/api/o', { method: 'POST', body: JSON.stringify({ title: 'hi' }) });\n  return resp;\n}\n",
            },
            [],
        ),
    ]


def run_phase14_benchmark() -> dict[str, Any]:
    graph_svc = ProjectGraphService()
    overall = Counter(tp=0, fp=0, tn=0, fn=0)
    case_level = Counter(tp=0, fp=0, tn=0, fn=0)
    by_cat: dict[str, Counter[str]] = defaultdict(Counter)
    by_rule: dict[str, Counter[str]] = defaultdict(Counter)
    t_start = time.perf_counter()

    cases = _build_benchmark_cases()
    for _cid, cat, pfs, srcs, exp_rules in cases:
        g_by_file, _ = graph_svc.analyze_dependencies(pfs, srcs, is_full_project=True)
        act_rules = [
            f.rule_id
            for items in g_by_file.values()
            for f in items
            if f.rule_id and f.rule_id.startswith(("API", "AUTH", "FPC", "FSQL", "DREACT"))
        ]
        exp_c, act_c = Counter(exp_rules), Counter(act_rules)
        for rid in set(exp_c) | set(act_c):
            tp = min(exp_c.get(rid, 0), act_c.get(rid, 0))
            fp = max(0, act_c.get(rid, 0) - exp_c.get(rid, 0))
            fn = max(0, exp_c.get(rid, 0) - act_c.get(rid, 0))
            overall["tp"] += tp
            overall["fp"] += fp
            overall["fn"] += fn
            by_cat[cat]["tp"] += tp
            by_cat[cat]["fp"] += fp
            by_cat[cat]["fn"] += fn
            by_rule[rid]["tp"] += tp
            by_rule[rid]["fp"] += fp
            by_rule[rid]["fn"] += fn
        if not exp_rules:
            if not act_rules:
                overall["tn"] += 1
                case_level["tn"] += 1
                by_cat[cat]["tn"] += 1
            else:
                case_level["fp"] += 1
        else:
            case_level["tp" if exp_c == act_c else "fn"] += 1

    latency_ms = round((time.perf_counter() - t_start) * 1000, 2)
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


def run_phase14_performance_suite(runs: int = 3) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for total_files in (100, 250, 500, 1000):
        pfiles: list[ProjectFile] = []
        srcs: dict[int, str] = {}
        for i in range(total_files):
            fid = i + 1
            if i % 2 == 0:
                rel, lang = f"backend/r_{i}.py", "Python"
                src = f"from fastapi import APIRouter\nr_{i} = APIRouter()\n@r_{i}.get('/api/item_{i}')\ndef ep_{i}(): return {{'id': {i}}}\n"
            else:
                rel, lang = f"frontend/c_{i}.ts", "TypeScript"
                src = f"export const load_{i} = () => fetch('/api/item_{i - 1}');\n"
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


def test_phase14_benchmarks_performance_and_repair_compat(tmp_path: Path) -> None:
    r1 = run_phase14_benchmark()
    r2 = run_phase14_benchmark()
    assert r1["rule_instance_metrics"] == r2["rule_instance_metrics"]
    assert r1["case_level_metrics"] == r2["case_level_metrics"]
    assert r1["excluded_count"] == 3
    assert r1["rule_instance_metrics"]["precision"] >= 0.95
    assert r1["rule_instance_metrics"]["recall"] >= 0.95

    perf = run_phase14_performance_suite(runs=3)
    assert [row["files"] for row in perf] == [100, 250, 500, 1000]
    for row in perf:
        assert row["duplicate_index_builds"] == 0
        assert row["median_runtime_ms"] < 15000

    # Repair lifecycle compatibility on API002 (HTTP method mismatch)
    ws = tmp_path.resolve() / "ws"
    proj_dir = ws / "p14_repair"
    proj_dir.mkdir(parents=True)
    settings = Settings(
        app_env="test",
        database_url=f"sqlite:///{(tmp_path.resolve() / 'p14.db').as_posix()}",
        gemini_api_key="AIzaFakePhase14RepairKey1234567890",
        gemini_model="gemini-2.5-flash",
        allowed_workspace_roots=[str(ws)],
        admin_password=TEST_ADMIN_PASSWORD,
    )
    be_src = "from fastapi import FastAPI\napp = FastAPI()\n@app.get('/api/ping')\ndef ping(): return {'ok': True}\n"
    fe_orig = "export const ping = () => fetch('/api/ping', { method: 'POST' });\n"
    fe_fixed = "export const ping = () => fetch('/api/ping');\n"
    with TestClient(create_app(settings)) as client:
        login_test_client(client)
        pid = client.post("/api/v1/projects", json={"name": "p14", "root_path": str(proj_dir)}).json()["id"]
        client.post(f"/api/v1/projects/{pid}/files/create", json={"relative_path": "backend/app.py", "content": be_src})
        fe_created = client.post(f"/api/v1/projects/{pid}/files/create", json={"relative_path": "frontend/api.ts", "content": fe_orig}).json()
        run = client.post(f"/api/v1/projects/{pid}/analyze", json={"use_gemini": False}).json()
        fid = next(f["id"] for f in client.get(f"/api/v1/analyses/{run['id']}/findings").json() if f["rule_id"] == "API002")
        payload = json.dumps({"summary": "Use GET", "explanation": "Match backend GET.", "expected_impact": "Fixes 405.", "potential_risks": "None.", "verification_recommendations": "Re-run.", "proposed_content": fe_fixed})
        with patch.object(GeminiRepairService, "_call_gemini_sync", return_value=payload):
            rep = client.post("/api/v1/repairs/generate", json={"project_id": pid, "file_id": fe_created["id"], "analysis_id": run["id"], "finding_id": fid, "expected_sha256": fe_created["sha256_hash"]})
        assert rep.status_code == 201
        rid = rep.json()["id"]
        assert rep.json()["approval_status"] == "awaiting_approval"
        assert (proj_dir / "frontend" / "api.ts").read_text(encoding="utf-8") == fe_orig
        assert client.get(f"/api/v1/repairs/{rid}/preview").status_code == 200
        assert client.post(f"/api/v1/repairs/{rid}/approve", json={"notes": "ok"}).status_code == 200
        app_res = client.post(f"/api/v1/repairs/{rid}/apply", json={"expected_original_sha256": fe_created["sha256_hash"]})
        assert app_res.status_code == 200
        assert (proj_dir / "frontend" / "api.ts").read_text(encoding="utf-8") == fe_fixed
        assert client.post(f"/api/v1/repairs/{rid}/verify").json()["verification_status"] == "passed"
        assert client.post(f"/api/v1/repairs/{rid}/rollback", json={"expected_current_sha256": app_res.json()["proposed_sha256"]}).status_code == 200
        assert (proj_dir / "frontend" / "api.ts").read_text(encoding="utf-8") == fe_orig
