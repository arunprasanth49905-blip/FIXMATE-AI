"""Phase 13.8–13.10: Multi-framework benchmarks, performance validation, and repair compatibility."""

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


_PHASE13_CASES: list[tuple[str, str, str, list[str]]] = [
    # --- Django positive (2+ per rule family) ---
    ("p13_dj001_raw", "Django", "from django.db import models\nclass U(models.Model):\n    n = models.CharField(max_length=10)\ndef q(x):\n    return U.objects.raw(f'SELECT * FROM u WHERE id={x}')\n", ["DJANGO001"]),
    ("p13_dj001_cursor", "Django", "from django.db import connection\ndef q(x):\n    cur = connection.cursor()\n    cur.execute('SELECT ' + x)\n", ["DJANGO001"]),
    ("p13_dj002_char_fk", "Django", "from django.db import models\nclass Post(models.Model):\n    title = models.CharField()\n    author = models.ForeignKey('auth.User')\n", ["DJANGO002", "DJANGO002"]),
    ("p13_dj003_mut_def", "Django", "from django.db import models\nclass Cfg(models.Model):\n    items = models.JSONField(default=[])\n", ["DJANGO003"]),
    ("p13_dj004_view_no_ret", "Django", "from django.http import HttpResponse\ndef home(request):\n    ok = True\n", ["DJANGO004"]),
    ("p13_dj005_dup_url", "Django", "from django.urls import path\ndef v(r): return None\nurlpatterns = [path('a/', v), path('a/', v)]\n", ["DJANGO005"]),
    # --- Django negative ---
    ("p13_dj_clean_model_view", "Django", "from django.db import models\nfrom django.http import HttpResponse\nclass Post(models.Model):\n    title = models.CharField(max_length=50)\n    author = models.ForeignKey('auth.User', on_delete=models.CASCADE)\n    tags = models.JSONField(default=dict)\ndef home(request):\n    return HttpResponse('ok')\n", []),
    ("p13_dj_clean_raw_param", "Django", "from django.db import models\nclass U(models.Model):\n    n = models.CharField(max_length=10)\ndef q(x):\n    return U.objects.raw('SELECT * FROM u WHERE id=%s', [x])\n", []),
    # --- Flask positive ---
    ("p13_fl001_no_ret", "Flask", "from flask import Flask\napp = Flask(__name__)\n@app.route('/a')\ndef a():\n    x = 1\n", ["FLASK001"]),
    ("p13_fl002_debug", "Flask", "from flask import Flask\napp = Flask(__name__)\napp.run(debug=True)\n", ["FLASK002"]),
    ("p13_fl003_dup", "Flask", "from flask import Blueprint\nbp = Blueprint('b', __name__)\n@bp.get('/x')\ndef x1(): return '1'\n@bp.get('/x')\ndef x2(): return '2'\n", ["FLASK003"]),
    ("p13_fl004_ctx", "Flask", "from flask import request\nval = request.args.get('k')\n", ["FLASK004"]),
    ("p13_fl005_err", "Flask", "from flask import Flask\napp = Flask(__name__)\n@app.errorhandler(500)\ndef err():\n    return 'err', 500\n", ["FLASK005"]),
    # --- Flask negative ---
    ("p13_fl_clean_methods", "Flask", "from flask import Flask\napp = Flask(__name__)\n@app.get('/x')\ndef gx(): return 'g'\n@app.post('/x')\ndef px(): return 'p'\n@app.errorhandler(500)\ndef err(e): return str(e), 500\n", []),
    # --- Pydantic positive ---
    ("p13_pd001_noncallable_factory", "Pydantic", "from pydantic import BaseModel, Field\nclass M(BaseModel):\n    xs: list = Field(default_factory=[])\n", ["PYDANTIC001"]),
    ("p13_pd002_val", "Pydantic", "from pydantic import BaseModel, field_validator\nclass M(BaseModel):\n    x: int\n    @field_validator('x')\n    def v(self, val): return val\n", ["PYDANTIC002"]),
    ("p13_pd003_mix", "Pydantic", "from pydantic import BaseModel, ConfigDict\nclass M(BaseModel):\n    model_config = ConfigDict()\n    class Config:\n        extra = 'ignore'\n", ["PYDANTIC003"]),
    ("p13_pd004_field", "Pydantic", "from pydantic import BaseModel, Field\nclass M(BaseModel):\n    x: int = Field(default=1, default_factory=int)\n", ["PYDANTIC004"]),
    ("p13_pd005_v1_in_v2", "Pydantic", "from pydantic import BaseModel, ConfigDict\nclass M(BaseModel):\n    model_config = ConfigDict()\n    x: int = 1\nm = M()\nd = m.dict()\n", ["PYDANTIC005"]),
    # --- Pydantic negative ---
    ("p13_pd_clean_v1", "Pydantic", "from pydantic import BaseModel, Field\nclass M(BaseModel):\n    class Config:\n        orm_mode = True\n    xs: list = Field(default_factory=list)\nm = M()\nd = m.dict()\n", []),
    ("p13_pd_clean_v2", "Pydantic", "from pydantic import BaseModel, ConfigDict, Field, field_validator\nclass M(BaseModel):\n    model_config = ConfigDict()\n    xs: list = Field(default_factory=list)\n    @field_validator('xs')\n    def chk(cls, v): return v\nm = M()\nd = m.model_dump()\n", []),
    ("p13_pd_clean_mutable_copy", "Pydantic", "from pydantic import BaseModel\nclass M(BaseModel):\n    items: list = []\n    config: dict = {}\n    extra: list = list()\n", []),
]

_EXCLUDED_CASES: list[dict[str, str]] = [
    {"id": "excl_p13_django_dynamic_urls", "framework": "Django", "reason": "Dynamic urlpatterns built via runtime loops/include() plugins are excluded."},
    {"id": "excl_p13_flask_dynamic_blueprint", "framework": "Flask", "reason": "Dynamically generated routes via add_url_rule() factories are excluded."},
    {"id": "excl_p13_pydantic_custom_base", "framework": "Pydantic", "reason": "Indirect BaseModel subclasses imported across external packages are excluded."},
]


def run_phase13_benchmark() -> dict[str, Any]:
    static_svc = StaticAnalysisService()
    graph_svc = ProjectGraphService()

    overall = Counter(tp=0, fp=0, tn=0, fn=0)
    case_level = Counter(tp=0, fp=0, tn=0, fn=0)
    by_framework: dict[str, Counter[str]] = defaultdict(Counter)
    by_rule: dict[str, Counter[str]] = defaultdict(Counter)
    t_start = time.perf_counter()

    def _score(fw: str, exp: list[str], act: list[str]) -> None:
        exp_c, act_c = Counter(exp), Counter(act)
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
        if not exp:
            if not act:
                overall["tn"] += 1
                case_level["tn"] += 1
                by_framework[fw]["tn"] += 1
            else:
                case_level["fp"] += 1
        else:
            case_level["tp" if exp_c == act_c else "fn"] += 1

    for _cid, fw, src, exp in _PHASE13_CASES:
        findings, _ = static_svc.analyze_file("Python", src)
        fw_rules = [
            f.rule_id
            for f in findings
            if f.rule_id and f.rule_id.startswith(("DJANGO", "FLASK", "PYDANTIC"))
        ]
        _score(fw, exp, fw_rules)

    # Cross-file Django URL-to-view parameter mismatch positive & negative
    pfs = [_make_pf(1, "views.py", "Python"), _make_pf(2, "urls.py", "Python")]
    cf_pos = {
        1: "from django.http import HttpResponse\ndef show(request): return HttpResponse('ok')\n",
        2: "from django.urls import path\nfrom views import show\nurlpatterns = [path('u/<int:uid>/', show)]\n",
    }
    g_pos, _ = graph_svc.analyze_dependencies(pfs, cf_pos, is_full_project=True)
    _score("Cross-File", ["DJANGO006"], [f.rule_id for f in g_pos.get(2, []) if f.rule_id == "DJANGO006"])

    cf_neg = {
        1: "from django.http import HttpResponse\ndef show(request, uid: int): return HttpResponse(str(uid))\n",
        2: cf_pos[2],
    }
    g_neg, _ = graph_svc.analyze_dependencies(pfs, cf_neg, is_full_project=True)
    _score("Cross-File", [], [f.rule_id for f in g_neg.get(2, []) if f.rule_id == "DJANGO006"])

    latency_ms = round((time.perf_counter() - t_start) * 1000, 2)
    return {
        "case_count": len(_PHASE13_CASES) + 2,
        "excluded_cases": _EXCLUDED_CASES,
        "excluded_count": len(_EXCLUDED_CASES),
        "latency_ms": latency_ms,
        "rule_instance_metrics": _compute_metrics_dict(overall["tp"], overall["fp"], overall["tn"], overall["fn"]),
        "case_level_metrics": _compute_metrics_dict(case_level["tp"], case_level["fp"], case_level["tn"], case_level["fn"]),
        "by_framework": {k: _compute_metrics_dict(c["tp"], c["fp"], c["tn"], c["fn"]) for k, c in sorted(by_framework.items())},
        "by_rule": {k: _compute_metrics_dict(c["tp"], c["fp"], 0, c["fn"]) for k, c in sorted(by_rule.items())},
    }


def run_phase13_performance_suite(runs: int = 3) -> list[dict[str, Any]]:
    static_svc = StaticAnalysisService()
    results: list[dict[str, Any]] = []
    for total_files in (100, 250, 500, 1000):
        pfiles: list[ProjectFile] = []
        srcs: dict[int, str] = {}
        for i in range(total_files):
            fid = i + 1
            mod = i % 3
            if mod == 0:
                rel, lang = f"dj/views_{i}.py", "Python"
                src = f"from django.http import HttpResponse\ndef v_{i}(request):\n    return HttpResponse('ok')\n"
            elif mod == 1:
                rel, lang = f"fl/app_{i}.py", "Python"
                src = f"from flask import Blueprint\nbp_{i} = Blueprint('b{i}', __name__)\n@bp_{i}.get('/{i}')\ndef h_{i}():\n    return 'ok'\n"
            else:
                rel, lang = f"pd/schema_{i}.py", "Python"
                src = f"from pydantic import BaseModel, Field\nclass S_{i}(BaseModel):\n    items: list = Field(default_factory=list)\n"
            pfiles.append(_make_pf(fid, rel, lang, size_bytes=len(src.encode("utf-8"))))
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
            for pf in pfiles:
                static_svc.analyze_file("Python", srcs[pf.id])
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


def test_phase13_benchmarks_performance_and_repair_compat(tmp_path: Path) -> None:
    r1 = run_phase13_benchmark()
    r2 = run_phase13_benchmark()
    assert r1["rule_instance_metrics"] == r2["rule_instance_metrics"]
    assert r1["case_level_metrics"] == r2["case_level_metrics"]
    assert r1["excluded_count"] == 3
    assert r1["rule_instance_metrics"]["precision"] >= 0.95
    assert r1["rule_instance_metrics"]["recall"] >= 0.95

    perf = run_phase13_performance_suite(runs=3)
    assert [row["files"] for row in perf] == [100, 250, 500, 1000]
    for row in perf:
        assert row["duplicate_index_builds"] == 0
        assert row["median_runtime_ms"] < 15000

    # Repair lifecycle compatibility on PYDANTIC001
    ws = tmp_path.resolve() / "ws"
    proj_dir = ws / "p13_repair"
    proj_dir.mkdir(parents=True)
    settings = Settings(
        app_env="test",
        database_url=f"sqlite:///{(tmp_path.resolve() / 'p13.db').as_posix()}",
        gemini_api_key="AIzaFakePhase13RepairKey1234567890",
        gemini_model="gemini-2.5-flash",
        allowed_workspace_roots=[str(ws)],
        admin_password=TEST_ADMIN_PASSWORD,
    )
    orig = "from pydantic import BaseModel, Field\nclass M(BaseModel):\n    tags: list = Field(default_factory=[])\n"
    fixed = "from pydantic import BaseModel, Field\nclass M(BaseModel):\n    tags: list = Field(default_factory=list)\n"
    with TestClient(create_app(settings)) as client:
        login_test_client(client)
        pid = client.post("/api/v1/projects", json={"name": "p13", "root_path": str(proj_dir)}).json()["id"]
        created = client.post(f"/api/v1/projects/{pid}/files/create", json={"relative_path": "schema.py", "content": orig}).json()
        run = client.post(f"/api/v1/projects/{pid}/analyze", json={"use_gemini": False}).json()
        fid = next(f["id"] for f in client.get(f"/api/v1/analyses/{run['id']}/findings").json() if f["rule_id"] == "PYDANTIC001")
        payload = json.dumps({"summary": "Use default_factory", "explanation": "Avoid mutable default.", "expected_impact": "Safe.", "potential_risks": "None.", "verification_recommendations": "Re-run.", "proposed_content": fixed})
        with patch.object(GeminiRepairService, "_call_gemini_sync", return_value=payload):
            rep = client.post("/api/v1/repairs/generate", json={"project_id": pid, "file_id": created["id"], "analysis_id": run["id"], "finding_id": fid, "expected_sha256": created["sha256_hash"]})
        assert rep.status_code == 201
        rid = rep.json()["id"]
        assert rep.json()["approval_status"] == "awaiting_approval"
        assert (proj_dir / "schema.py").read_text(encoding="utf-8") == orig
        assert client.get(f"/api/v1/repairs/{rid}/preview").status_code == 200
        assert client.post(f"/api/v1/repairs/{rid}/approve", json={"notes": "ok"}).status_code == 200
        app_res = client.post(f"/api/v1/repairs/{rid}/apply", json={"expected_original_sha256": created["sha256_hash"]})
        assert app_res.status_code == 200
        assert (proj_dir / "schema.py").read_text(encoding="utf-8") == fixed
        assert client.post(f"/api/v1/repairs/{rid}/verify").json()["verification_status"] == "passed"
        assert client.post(f"/api/v1/repairs/{rid}/rollback", json={"expected_current_sha256": app_res.json()["proposed_sha256"]}).status_code == 200
        assert (proj_dir / "schema.py").read_text(encoding="utf-8") == orig
