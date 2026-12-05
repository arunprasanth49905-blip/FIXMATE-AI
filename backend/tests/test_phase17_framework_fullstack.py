"""Phase 17.4 & 17.5 & 17.9: Rule uniqueness (DJANGO005 vs DJANGO006), Django include/re_path, axios auth/window, and repair lifecycle."""

import ast
import json
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from tests.conftest import TEST_ADMIN_PASSWORD, login_test_client

from app.core.config import Settings
from app.main import create_app
from app.models.project_file import ProjectFile
from app.services.framework_analysis_service import analyze_python_frameworks
from app.services.gemini_repair_service import GeminiRepairService
from app.services.project_graph_service import ProjectGraphService
from app.services.symbol_index_service import ModuleIndex, SymbolIndexService


def _make_pf(fid: int, path: str, lang: str) -> ProjectFile:
    return ProjectFile(
        id=fid,
        project_id=1,
        relative_path=path,
        language=lang,
        size_bytes=256,
        status="active",
    )


def _run_stack(files: list[tuple[str, str, str]]) -> dict[str, list[str]]:
    indexer = SymbolIndexService()
    graph = ProjectGraphService(symbol_index=indexer)
    pfs = [_make_pf(i + 1, p, lang) for i, (p, lang, _) in enumerate(files)]
    srcs = {pf.id: files[i][2] for i, pf in enumerate(pfs)}
    cache: dict[int, ModuleIndex] = {}
    findings_map, _ = graph.analyze_dependencies(
        pfs, srcs, is_full_project=True, precomputed_indices=cache
    )
    return {pf.relative_path: [f.rule_id for f in findings_map.get(pf.id, [])] for pf in pfs}


def test_django_rule_ownership_split_django005_vs_django006() -> None:
    dup_url_src = (
        "from django.urls import path\n"
        "def v(request):\n"
        "    return None\n"
        "urlpatterns = [path('a/', v), path('a/', v)]\n"
    )
    fw_rules = [f.rule_id for f in analyze_python_frameworks(ast.parse(dup_url_src), dup_url_src)]
    assert "DJANGO005" in fw_rules

    cross_file = _run_stack([
        (
            "shop/views.py",
            "Python",
            "from django.http import HttpResponse\n"
            "def item_detail(request):\n"
            "    return HttpResponse('ok')\n",
        ),
        (
            "shop/urls.py",
            "Python",
            "from django.urls import path\n"
            "from shop.views import item_detail\n"
            "urlpatterns = [path('items/<int:pk>/', item_detail)]\n",
        ),
    ])
    assert "DJANGO006" in cross_file["shop/urls.py"]
    assert "DJANGO005" not in cross_file["shop/urls.py"]


def test_phase17_fullstack_positive_cases() -> None:
    # 1. Axios cookie auth withCredentials: false -> AUTH003 (emitted once)
    res_axios_cookie = _run_stack([
        (
            "backend/app.py",
            "Python",
            "from fastapi import FastAPI, Depends, Cookie\n"
            "app = FastAPI()\n"
            "def get_current_user(session: str = Cookie(None)):\n"
            "    return session\n"
            "@app.get('/api/profile')\n"
            "def profile(user=Depends(get_current_user)):\n"
            "    return {'id': 1}\n",
        ),
        (
            "frontend/api.ts",
            "TypeScript",
            "import axios from 'axios';\n"
            "export async function loadProfile() {\n"
            "  return axios.get('/api/profile', { withCredentials: false });\n"
            "}\n",
        ),
    ])
    assert res_axios_cookie["frontend/api.ts"].count("AUTH003") == 1

    # 2. Axios bearer route missing Authorization header -> AUTH001
    res_axios_bearer = _run_stack([
        (
            "backend/app.py",
            "Python",
            "from fastapi import FastAPI, Depends\n"
            "from fastapi.security import HTTPBearer\n"
            "app = FastAPI()\n"
            "bearer = HTTPBearer()\n"
            "@app.get('/api/secret')\n"
            "def secret(creds=Depends(bearer)):\n"
            "    return {'ok': True}\n",
        ),
        (
            "frontend/api.ts",
            "TypeScript",
            "import axios from 'axios';\n"
            "export async function loadSecret() {\n"
            "  return axios.get('/api/secret');\n"
            "}\n",
        ),
    ])
    assert "AUTH001" in res_axios_bearer["frontend/api.ts"]

    # 3. Django include() + re_path() mismatch when frontend calls wrong path -> ROUTE001
    res_dj_miss = _run_stack([
        (
            "proj/urls.py",
            "Python",
            "from django.urls import path, include\n"
            "urlpatterns = [path('api/', include('orders.urls'))]\n",
        ),
        (
            "orders/urls.py",
            "Python",
            "from django.urls import re_path\n"
            "from orders.views import get_order\n"
            "urlpatterns = [re_path(r'^orders/(?P<oid>\\d+)/$', get_order)]\n",
        ),
        (
            "orders/views.py",
            "Python",
            "from django.http import JsonResponse\n"
            "def get_order(request, oid):\n"
            "    return JsonResponse({'id': oid})\n",
        ),
        (
            "frontend/orders.ts",
            "TypeScript",
            "export async function fetchOrder() {\n"
            "  return fetch('/api/wrong-orders/42');\n"
            "}\n",
        ),
    ])
    assert "DREACT001" in res_dj_miss["frontend/orders.ts"]


def test_phase17_fullstack_negative_cases() -> None:
    # 1. Django include() + re_path() matching frontend call -> NO ROUTE001
    res_dj_ok = _run_stack([
        (
            "proj/urls.py",
            "Python",
            "from django.urls import path, include\n"
            "urlpatterns = [path('api/', include('orders.urls'))]\n",
        ),
        (
            "orders/urls.py",
            "Python",
            "from django.urls import re_path\n"
            "from orders.views import get_order\n"
            "urlpatterns = [re_path(r'^orders/(?P<oid>\\d+)/$', get_order)]\n",
        ),
        (
            "orders/views.py",
            "Python",
            "from django.http import JsonResponse\n"
            "def get_order(request, oid):\n"
            "    return JsonResponse({'id': oid})\n",
        ),
        (
            "frontend/orders.ts",
            "TypeScript",
            "export async function fetchOrder() {\n"
            "  return fetch('/api/orders/42');\n"
            "}\n",
        ),
    ])
    assert "DREACT001" not in res_dj_ok["frontend/orders.ts"]

    # 2. Axios withCredentials: true on cookie endpoint -> NO AUTH003
    res_axios_ok = _run_stack([
        (
            "backend/app.py",
            "Python",
            "from fastapi import FastAPI, Depends, Cookie\n"
            "app = FastAPI()\n"
            "def get_current_user(session: str = Cookie(None)):\n"
            "    return session\n"
            "@app.get('/api/profile')\n"
            "def profile(user=Depends(get_current_user)):\n"
            "    return {'id': 1}\n",
        ),
        (
            "frontend/api.ts",
            "TypeScript",
            "import axios from 'axios';\n"
            "export async function loadProfile() {\n"
            "  return axios.get('/api/profile', { withCredentials: true });\n"
            "}\n",
        ),
    ])
    assert "AUTH003" not in res_axios_ok["frontend/api.ts"]

    # 3. Axios bounded window does NOT leak Authorization header from adjacent call
    res_window_ok = _run_stack([
        (
            "backend/app.py",
            "Python",
            "from fastapi import FastAPI, Depends\n"
            "from fastapi.security import HTTPBearer\n"
            "app = FastAPI()\n"
            "bearer = HTTPBearer()\n"
            "@app.get('/api/a')\n"
            "def a(creds=Depends(bearer)):\n"
            "    return {'ok': True}\n"
            "@app.get('/api/b')\n"
            "def b(creds=Depends(bearer)):\n"
            "    return {'ok': True}\n",
        ),
        (
            "frontend/api.ts",
            "TypeScript",
            "import axios from 'axios';\n"
            "export async function callBoth(tok: string) {\n"
            "  const r1 = await axios.get('/api/a');\n"
            "  const r2 = await axios.get('/api/b', { headers: { Authorization: `Bearer ${tok}` } });\n"
            "  return [r1, r2];\n"
            "}\n",
        ),
    ])
    assert "AUTH001" in res_window_ok["frontend/api.ts"]


def test_phase17_repair_lifecycle_detect_to_rollback(tmp_path: Path) -> None:
    ws = tmp_path.resolve() / "ws"
    proj_dir = ws / "p17_repair"
    proj_dir.mkdir(parents=True)
    original_src = (
        "import time\n"
        "async def run(flag: bool) -> None:\n"
        "    if flag:\n"
        "        time.sleep(1)\n"
    )
    patched_src = (
        "import asyncio\n"
        "async def run(flag: bool) -> None:\n"
        "    if flag:\n"
        "        await asyncio.sleep(1)\n"
    )
    settings = Settings(
        app_env="test",
        database_url=f"sqlite:///{(tmp_path.resolve() / 'p17.db').as_posix()}",
        gemini_api_key="AIzaFakePhase17RepairKey1234567890",
        gemini_model="gemini-2.5-flash",
        allowed_workspace_roots=[str(ws)],
        admin_password=TEST_ADMIN_PASSWORD,
    )
    with TestClient(create_app(settings)) as client:
        login_test_client(client)
        pid = client.post("/api/v1/projects", json={"name": "p17", "root_path": str(proj_dir)}).json()["id"]
        created = client.post(
            f"/api/v1/projects/{pid}/files/create",
            json={"relative_path": "worker.py", "content": original_src},
        ).json()
        run = client.post(f"/api/v1/projects/{pid}/analyze", json={"use_gemini": False}).json()
        fid = next(
            f["id"]
            for f in client.get(f"/api/v1/analyses/{run['id']}/findings").json()
            if f["rule_id"] == "ASYNC005"
        )
        payload = json.dumps({
            "summary": "Replace blocking time.sleep with await asyncio.sleep",
            "explanation": "Avoid blocking the event loop inside async def.",
            "expected_impact": "Non-blocking async execution.",
            "potential_risks": "None.",
            "verification_recommendations": "Re-run analysis.",
            "proposed_content": patched_src,
        })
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
        assert client.post(f"/api/v1/repairs/{rid}/approve", json={"notes": "ok"}).status_code == 200
        app_res = client.post(
            f"/api/v1/repairs/{rid}/apply",
            json={"expected_original_sha256": created["sha256_hash"]},
        )
        assert app_res.status_code == 200
        assert "asyncio.sleep" in (proj_dir / "worker.py").read_text(encoding="utf-8")
        assert client.post(f"/api/v1/repairs/{rid}/verify").json()["verification_status"] == "passed"
        rb = client.post(
            f"/api/v1/repairs/{rid}/rollback",
            json={"expected_current_sha256": app_res.json()["proposed_sha256"]},
        )
        assert rb.status_code == 200
        assert (proj_dir / "worker.py").read_text(encoding="utf-8") == original_src
